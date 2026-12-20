//===-- Background.cpp - Build an index in a background thread ------------===//
//
// Part of the LLVM Project, under the Apache License v2.0 with LLVM Exceptions.
// See https://llvm.org/LICENSE.txt for license information.
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
//
//===----------------------------------------------------------------------===//

#include "index/Background.h"
#include "Compiler.h"
#include "Config.h"
#include "Headers.h"
#include "ModulesBuilder.h"
#include "ProjectTargets.h"
#include "SourceCode.h"
#include "URI.h"
#include "index/BackgroundIndexLoader.h"
#include "index/FileIndex.h"
#include "index/Index.h"
#include "index/IndexAction.h"
#include "index/MemIndex.h"
#include "index/Ref.h"
#include "index/Relation.h"
#include "index/Serialization.h"
#include "index/Symbol.h"
#include "index/SymbolCollector.h"
#include "support/Context.h"
#include "support/Logger.h"
#include "support/Path.h"
#include "support/Threading.h"
#include "support/ThreadsafeFS.h"
#include "support/Trace.h"
#include "clang/Basic/SourceLocation.h"
#include "clang/Basic/SourceManager.h"
#include "clang/Basic/Stack.h"
#include "clang/Frontend/FrontendAction.h"
#include "clang/Serialization/ASTReader.h"
#include "llvm/ADT/ArrayRef.h"
#include "llvm/ADT/ScopeExit.h"
#include "llvm/ADT/STLExtras.h"
#include "llvm/ADT/StringMap.h"
#include "llvm/ADT/StringSet.h"
#include "llvm/ADT/StringRef.h"
#include "llvm/Support/Error.h"
#include "llvm/Support/Path.h"
#include "llvm/Support/Threading.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstddef>
#include <memory>
#include <mutex>
#include <numeric>
#include <optional>
#include <queue>
#include <random>
#include <string>
#include <thread>
#include <utility>
#include <vector>

namespace clang {
namespace clangd {
namespace {

// We cannot use vfs->makeAbsolute because Cmd.FileName is either absolute or
// relative to Cmd.Directory, which might not be the same as current working
// directory.
llvm::SmallString<128> getAbsolutePath(const tooling::CompileCommand &Cmd) {
  llvm::SmallString<128> AbsolutePath;
  if (llvm::sys::path::is_absolute(Cmd.Filename)) {
    AbsolutePath = Cmd.Filename;
  } else {
    AbsolutePath = Cmd.Directory;
    llvm::sys::path::append(AbsolutePath, Cmd.Filename);
    llvm::sys::path::remove_dots(AbsolutePath, true);
  }
  return AbsolutePath;
}

std::string fileKey(PathRef File) {
#ifdef _WIN32
  return llvm::StringRef(llvm::sys::path::native(File)).lower();
#else
  return File.str();
#endif
}

void rememberEdges(llvm::StringMap<std::vector<Path>> &Includes, PathRef File,
                   const IncludeGraphNode &Node, const ProjectTargets *Targets) {
  auto &Edges = Includes[fileKey(File)];
  std::vector<Path> Previous;
  Previous.swap(Edges);
  for (auto URIString : Node.DirectIncludes) {
    auto Header = URI::resolve(URIString, File);
    if (Header)
      Edges.push_back(std::move(*Header));
    else
      llvm::consumeError(Header.takeError());
  }
  if (Targets)
    Targets->replaceIncludes(File, Previous, Edges);
}

// Walk all includers, even if several TUs share a nested header. Visiting a
// file only once also handles include cycles.
llvm::StringSet<> affected(const llvm::StringMap<std::vector<Path>> &Includes,
                           std::vector<Path> Work) {
  llvm::StringMap<std::vector<Path>> Includers;
  for (const auto &Entry : Includes)
    for (const auto &Header : Entry.second)
      Includers[fileKey(Header)].push_back(Entry.first().str());
  llvm::StringSet<> Seen;
  while (!Work.empty()) {
    Path Key = std::move(Work.back());
    Work.pop_back();
    if (!Seen.insert(Key).second)
      continue;
    auto It = Includers.find(Key);
    if (It != Includers.end())
      Work.insert(Work.end(), It->second.begin(), It->second.end());
  }
  return Seen;
}

bool shardIsStale(const LoadedShard &LS, llvm::vfs::FileSystem *FS) {
  if (!LS.Shard || LS.HadErrors)
    return true;
  auto Buf = FS->getBufferForFile(LS.AbsolutePath);
  if (!Buf) {
    vlog("Background-index: Couldn't read {0} to validate stored index: {1}",
         LS.AbsolutePath, Buf.getError().message());
    return true;
  }
  return digest(Buf->get()->getBuffer()) != LS.Digest;
}

} // namespace

BackgroundIndex::BackgroundIndex(
    const ThreadsafeFS &TFS, const GlobalCompilationDatabase &CDB,
    BackgroundIndexStorage::Factory IndexStorageFactory, Options Opts)
    : SwapIndex(std::make_unique<MemIndex>()), TFS(TFS), CDB(CDB),
      IndexingPriority(Opts.IndexingPriority),
      ContextProvider(std::move(Opts.ContextProvider)),
      Targets(std::move(Opts.Targets)),
      ModulesManager(Opts.ModulesManager),
      IndexedSymbols(IndexContents::All, Opts.SupportContainedRefs),
      Rebuilder(this, &IndexedSymbols, Opts.ThreadPoolSize),
      IndexStorageFactory(std::move(IndexStorageFactory)),
      Queue(std::move(Opts.OnProgress), Opts.ThreadPoolSize, bool(Targets)),
      CommandsChanged(
          CDB.watch([&](const std::vector<std::string> &ChangedFiles) {
            enqueue(ChangedFiles);
          })) {
  assert(Opts.ThreadPoolSize > 0 && "Thread pool size can't be zero.");
  assert(this->IndexStorageFactory && "Storage factory can not be null!");
  log("Background index worker limit: {0}", Opts.ThreadPoolSize);
  if (Targets)
    log("Large import worker limit: {0}", Queue.largeLimit());
  for (unsigned I = 0; I < Opts.ThreadPoolSize; ++I) {
    ThreadPool.runAsync("background-worker-" + llvm::Twine(I + 1),
                        [this, Ctx(Context::current().clone())]() mutable {
                          clang::noteBottomOfStack();
                          WithContext BGContext(std::move(Ctx));
                          Queue.work([&] {
                            Rebuilder.idle();
                            log("Background index idle");
                          });
                        });
  }
}

BackgroundIndex::~BackgroundIndex() {
  stop();
  ThreadPool.wait();
}

BackgroundQueue::Task BackgroundIndex::changedFilesTask(
    const std::vector<std::string> &ChangedFiles) {
  BackgroundQueue::Task T([this, ChangedFiles] {
    trace::Span Tracer("BackgroundIndexEnqueue");

    std::optional<WithContext> WithProvidedContext;
    if (ContextProvider)
      WithProvidedContext.emplace(ContextProvider(/*Path=*/""));

    // We're doing this asynchronously, because we'll read shards here too.
    log("Enqueueing {0} commands for indexing", ChangedFiles.size());
    SPAN_ATTACH(Tracer, "files", int64_t(ChangedFiles.size()));

    Queue.append(loadProject(ChangedFiles));
  });

  T.QueuePri = LoadShards;
  T.ThreadPri = llvm::ThreadPriority::Default;
  return T;
}

static llvm::StringRef filenameWithoutExtension(llvm::StringRef Path) {
  Path = llvm::sys::path::filename(Path);
  return Path.drop_back(llvm::sys::path::extension(Path).size());
}

BackgroundQueue::Task BackgroundIndex::indexFileTask(std::string Path,
                                                     std::string Variant) {
  std::string Tag = filenameWithoutExtension(Path).str();
  auto Rank =
      Targets ? Targets->indexRank(Path) : std::pair<unsigned, unsigned>{};
  BackgroundQueue::Task T([this, Path(std::move(Path)), Variant] {
    std::optional<WithContext> WithProvidedContext;
    if (ContextProvider)
      WithProvidedContext.emplace(ContextProvider(Path));
    std::optional<tooling::CompileCommand> Cmd;
    if (Variant.empty())
      Cmd = CDB.getCompileCommand(Path);
    else {
      std::lock_guard<std::mutex> Publish(PublishMu);
      Cmd = Variants.find(Variant)->second.Command;
    }
    if (!Cmd)
      return;
    if (auto Error = index(std::move(*Cmd), Variant))
      elog("Indexing {0} failed: {1}", Path, std::move(Error));
  });
  T.QueuePri = IndexFile;
  T.IndexRank = Rank;
  T.ThreadPri = IndexingPriority;
  T.Tag = std::move(Tag);
  // The queue remembers keys for its entire lifetime. A later edit must
  // be able to schedule this TU again, including while it is being parsed.
  return T;
}

std::vector<InstantiatedMember>
BackgroundIndex::instantiatedMembers(PathRef File, unsigned Offset,
                                     llvm::StringRef Name) {
  std::vector<InstantiatedMember> Result;
  auto Key = fileKey(File);
  std::lock_guard<std::mutex> Lock(ShardVersionsMu);
  if (PendingInvalidations.load())
    return Result;
  for (const auto &Shard : MemberShards) {
    const auto &Members = Shard.second;
    auto It = llvm::lower_bound(Members, Offset, [](const auto &M, unsigned O) {
      return M.Offset < O;
    });
    for (; It != Members.end() && It->Offset == Offset; ++It)
      if (It->Name == Name && fileKey(It->File) == Key)
        Result.push_back(*It);
  }
  return Result;
}

bool BackgroundIndex::matches(PathRef File, llvm::StringRef Contents) {
  auto Hash = digest(Contents);
  FileDigest Expected;
  {
    std::lock_guard<std::mutex> Lock(ShardVersionsMu);
    auto It = ShardVersions.find(File);
    if (PendingInvalidations.load() || It == ShardVersions.end() ||
        It->second.HadErrors)
      return false;
    Expected = It->second.Digest;
  }
  if (Expected == Hash)
    return true;
  // Some LSP clients normalize CRLF to LF. Reconstruct the original bytes
  // and require an exact shard digest. Never ignore other whitespace or
  // change offsets inside a line. Mixed line endings stay on the AST path.
  if (!isHeaderFile(File) || Contents.contains('\r') || !Contents.contains('\n'))
    return false;
  std::string CRLF;
  CRLF.reserve(Contents.size() + Contents.count('\n'));
  while (!Contents.empty()) {
    auto Pos = Contents.find('\n');
    CRLF.append(Contents.take_front(Pos));
    if (Pos == llvm::StringRef::npos)
      break;
    CRLF.append("\r\n");
    Contents = Contents.drop_front(Pos + 1);
  }
  return digest(CRLF) == Expected && !PendingInvalidations.load();
}

// SDK and other unowned headers have no CMake target. Follow the compiler's
// actual include edges. A declaration shard may also record a definition
// from another TU. Require the definition's own shard in this closure.
BackgroundIndex::IncludedSymbol
BackgroundIndex::includedSymbol(PathRef File, SymbolID ID) {
  std::unique_lock<std::mutex> Lock(PublishMu, std::try_to_lock);
  if (!Lock || PendingInvalidations.load())
    return {};
  llvm::StringSet<> Seen;
  std::vector<Path> Work{fileKey(File)};
  Seen.insert(Work.front());
  IncludedSymbol Match;
  while (!Work.empty()) {
    auto It = Includes.find(Work.back());
    Work.pop_back();
    if (It == Includes.end())
      continue;
    for (const auto &Header : It->second) {
      auto Key = fileKey(Header);
      if (!Seen.insert(Key).second)
        continue;
      Work.push_back(std::move(Key));
      auto URI = clangd::URI::create(Header).toString();
      auto Slab = IndexedSymbols.snapshot(URI);
      if (!Slab)
        continue;
      auto S = Slab->find(ID);
      if (S == Slab->end() || !S->CanonicalDeclaration)
        continue;
      if (S->CanonicalDeclaration.FileURI == URI) {
        if (Match.Declaration)
          return {};
        Match.Declaration = Slab;
      }
      if (S->Definition && S->Definition.FileURI == URI) {
        if (Match.Definition)
          return {};
        Match.Definition = Slab;
      }
    }
  }
  if (Match.Definition &&
      (!Match.Declaration ||
       !(Match.Definition->find(ID)->CanonicalDeclaration ==
         Match.Declaration->find(ID)->CanonicalDeclaration)))
    return {};
  return Match;
}

void BackgroundIndex::filesChanged(const std::vector<Path> &Files) {
  ++PendingInvalidations;
  ++Revision;
  BackgroundQueue::Task T([this, Files] {
    llvm::scope_exit Done([&] { --PendingInvalidations; });
    std::lock_guard<std::mutex> Publish(PublishMu);
    auto FS = TFS.view(std::nullopt);
    std::vector<Path> Changed;
    for (const auto &File : Files) {
      auto Buffer = FS->getBufferForFile(File);
      auto It = ShardVersions.find(File);
      if (It != ShardVersions.end() && Buffer &&
          It->second.Digest == digest((*Buffer)->getBuffer()))
        continue;
      Changed.push_back(fileKey(File));
    }
    if (Changed.empty())
      return;
    auto Dirty = affected(Includes, std::move(Changed));
    for (auto &Entry : Variants) {
      auto &Info = Entry.second;
      if (!llvm::any_of(Dirty, [&](const auto &Key) {
            return Key.first() == fileKey(Info.File) || Info.Inputs.contains(Key.first());
          }))
        continue;
      IndexedSymbols.update(Entry.first(), nullptr, nullptr, nullptr, false);
      {
        std::lock_guard<std::mutex> Lock(ShardVersionsMu);
        MemberShards.erase(Entry.first());
      }
      if (FS->exists(Info.File))
        Queue.push(indexFileTask(Info.File, Entry.first().str()));
    }
    {
      std::lock_guard<std::mutex> Lock(ShardVersionsMu);
      // StringMap deletion can move other entries into the vacated bucket.
      ShardVersions.remove_if([&](const auto &Current) {
        if (!Dirty.contains(fileKey(Current.first())))
          return false;
        IndexedSymbols.update(URI::create(Current.first()).toString(), nullptr,
                              nullptr, nullptr, false);
        MemberShards.erase(Current.first());
        return true;
      });
    }
    for (auto &Entry : Dirty) {
      auto It = ProjectFiles.find(Entry.first());
      if (It != ProjectFiles.end() && FS->exists(It->second))
        Queue.push(indexFileTask(It->second));
    }
    Rebuilder.indexedTU();
  });
  T.QueuePri = LoadShards;
  T.ThreadPri = llvm::ThreadPriority::Default;
  Queue.push(std::move(T));
}

void BackgroundIndex::boostRelated(llvm::StringRef Path) {
  if (isHeaderFile(Path))
    Queue.boost(filenameWithoutExtension(Path), IndexBoostedFile);
}

/// Given index results from a TU, only update symbols coming from files that
/// are different or missing from than \p ShardVersionsSnapshot. Also stores new
/// index information on IndexStorage.
void BackgroundIndex::update(
    llvm::StringRef MainFile, IndexFileIn Index,
    const llvm::StringMap<ShardVersion> &ShardVersionsSnapshot,
    bool HadErrors) {
  // Keys are URIs.
  llvm::StringMap<std::pair<Path, FileDigest>> FilesToUpdate;
  // Note that sources do not contain any information regarding missing headers,
  // since we don't even know what absolute path they should fall in.
  for (const auto &IndexIt : *Index.Sources) {
    const auto &IGN = IndexIt.getValue();
    auto AbsPath = URI::resolve(IGN.URI, MainFile);
    if (!AbsPath) {
      elog("Failed to resolve URI: {0}", AbsPath.takeError());
      continue;
    }
    if (fileKey(*AbsPath) != fileKey(MainFile) &&
        ProjectFiles.contains(fileKey(*AbsPath)))
      continue; // An imported interface has its own command and shard.
    rememberEdges(Includes, *AbsPath, IGN, Targets.get());
    const auto DigestIt = ShardVersionsSnapshot.find(*AbsPath);
    // File has different contents, or indexing was successful this time.
    if (DigestIt == ShardVersionsSnapshot.end() ||
        DigestIt->getValue().Digest != IGN.Digest ||
        (DigestIt->getValue().HadErrors && !HadErrors))
      FilesToUpdate[IGN.URI] = {std::move(*AbsPath), IGN.Digest};
  }

  // Shard slabs into files.
  auto Members = std::move(Index.Members);
  FileShardedIndex ShardedIndex(std::move(Index));

  // Build and store new slabs for each updated file.
  for (const auto &FileIt : FilesToUpdate) {
    auto Uri = FileIt.first();
    auto IF = ShardedIndex.getShard(Uri);
    assert(IF && "no shard for file in Index.Sources?");
    PathRef Path = FileIt.getValue().first;

    // Only store command line hash for main files of the TU, since our
    // current model keeps only one version of a header file.
    const bool IsMain = fileKey(Path) == fileKey(MainFile);
    if (!IsMain)
      IF->Cmd.reset();
    else
      IF->Members = std::move(Members);

    const auto &Hash = FileIt.getValue().second;
    auto Previous = ShardVersions.find(Path);
    if (!IsMain && Previous != ShardVersions.end() &&
        Previous->second.Digest == Hash && !Previous->second.HadErrors &&
        !(Previous->second.EmptySymbols && !IF->Symbols->empty()))
      continue;
    // We need to store shards before updating the index, since the latter
    // consumes slabs.
    // FIXME: Also skip serializing the shard if it is already up-to-date.
    if (auto Error = IndexStorageFactory(Path)->storeShard(Path, *IF))
      elog("Failed to write background-index shard for file {0}: {1}", Path,
           std::move(Error));

    {
      std::lock_guard<std::mutex> Lock(ShardVersionsMu);
      auto DigestIt = ShardVersions.try_emplace(Path);
      ShardVersion &SV = DigestIt.first->second;
      SV.Digest = Hash;
      SV.HadErrors = HadErrors;
      SV.EmptySymbols = IF->Symbols->empty();
      if (IsMain)
        MemberShards[Path] = std::move(IF->Members);

      IndexedSymbols.update(
          Uri, std::make_unique<SymbolSlab>(std::move(*IF->Symbols)),
          std::make_unique<RefSlab>(std::move(*IF->Refs)),
          std::make_unique<RelationSlab>(std::move(*IF->Relations)),
          IsMain);
    }
  }
}

void BackgroundIndex::publishVariant(PathRef Key, VariantInfo &Info,
                                     IndexFileIn Index) {
  Info.Inputs.clear();
  {
    std::lock_guard<std::mutex> Lock(ShardVersionsMu);
    MemberShards[Key] = std::move(Index.Members);
  }
  for (auto &Source : *Index.Sources) {
    auto File = URI::resolve(Source.first(), Info.File);
    if (File)
      Info.Inputs[fileKey(*File)] = Source.second.Digest;
    else
      llvm::consumeError(File.takeError());
  }
  // Only the slab key is synthetic. All references and locations retain
  // the real URI, including when two targets share the same source.
  IndexedSymbols.update(
      Key, std::make_unique<SymbolSlab>(std::move(*Index.Symbols)),
      Index.Refs ? std::make_unique<RefSlab>(std::move(*Index.Refs)) : nullptr,
      Index.Relations ? std::make_unique<RelationSlab>(std::move(*Index.Relations))
                      : nullptr,
      true);
}

bool BackgroundIndex::restoreVariant(PathRef Key, VariantInfo &Info) {
  auto Stored = IndexStorageFactory(Info.File)->loadShard(Key);
  if (!Stored || !Stored->Symbols || !Stored->Sources || !Stored->Cmd ||
      !Stored->HasMemberSection ||
      Stored->Cmd->Directory != Info.Command.Directory ||
      Stored->Cmd->CommandLine != Info.Command.CommandLine)
    return false;
  auto FS = TFS.view(std::nullopt);
  bool FoundMain = false;
  for (const auto &Source : *Stored->Sources) {
    if (Source.second.Flags & IncludeGraphNode::SourceFlag::HadErrors)
      return false;
    auto File = URI::resolve(Source.first(), Info.File);
    if (!File) {
      llvm::consumeError(File.takeError());
      return false;
    }
    FoundMain |= fileKey(*File) == fileKey(Info.File);
    auto Buffer = FS->getBufferForFile(*File);
    if (!Buffer || digest((*Buffer)->getBuffer()) != Source.second.Digest)
      return false;
  }
  if (!FoundMain)
    return false;
  publishVariant(Key, Info, std::move(*Stored));
  return true;
}

llvm::Error BackgroundIndex::index(tooling::CompileCommand Cmd,
                                   llvm::StringRef Variant) {
  trace::Span Tracer("BackgroundIndex");
  SPAN_ATTACH(Tracer, "file", Cmd.Filename);
  auto AbsolutePath = getAbsolutePath(Cmd);
  llvm::sys::path::native(AbsolutePath);
  const auto Started = Revision.load();

  auto FS = TFS.view(Cmd.Directory);
  auto Buf = FS->getBufferForFile(AbsolutePath);
  if (!Buf)
    return llvm::errorCodeToError(Buf.getError());
  auto Hash = digest(Buf->get()->getBuffer());

  // Take a snapshot of the versions to avoid locking for each file in the TU.
  llvm::StringMap<ShardVersion> ShardVersionsSnapshot;
  {
    std::lock_guard<std::mutex> Lock(ShardVersionsMu);
    ShardVersionsSnapshot = ShardVersions;
    // A dependency or command can change without changing the TU's bytes.
    ShardVersionsSnapshot.erase(AbsolutePath);
  }

  vlog("Indexing {0} (digest:={1})", Cmd.Filename, llvm::toHex(Hash));
  ParseInputs Inputs;
  Inputs.TFS = &TFS;
  Inputs.CompileCommand = std::move(Cmd);
  IgnoreDiagnostics IgnoreDiags;
  auto CI = buildCompilerInvocation(Inputs, IgnoreDiags);
  if (!CI)
    return error("Couldn't build compiler invocation");

  // Use the same module builder as the foreground AST. The prerequisite
  // object owns the readable PCM versions until the indexing action ends.
  std::unique_ptr<PrerequisiteModules> Modules;
  if (ModulesManager) {
    Modules = ModulesManager->buildPrerequisiteModulesFor(AbsolutePath, TFS);
    Modules->adjustHeaderSearchOptions(CI->getHeaderSearchOpts());
  }

  auto Clang =
      prepareCompilerInstance(std::move(CI), /*Preamble=*/nullptr,
                              std::move(*Buf), std::move(FS), IgnoreDiags);
  if (!Clang)
    return error("Couldn't build compiler instance");

  SymbolCollector::Options IndexOpts;
  // Creates a filter to not collect index results from files with unchanged
  // digests.
  IndexOpts.FileFilter = [&ShardVersionsSnapshot, Variant, Native = bool(Modules)](
                             const SourceManager &SM, FileID FID) {
    // Imported declarations belong to their producer's own index shard.
    if (Native && SM.isLoadedFileID(FID))
      return false;
    const auto F = SM.getFileEntryRefForID(FID);
    if (!F)
      return false; // Skip invalid files.
    if (!Variant.empty())
      return FID == SM.getMainFileID() ||
             !SM.isInSystemHeader(SM.getLocForStartOfFile(FID));
    auto AbsPath = getCanonicalPath(*F, SM.getFileManager());
    if (!AbsPath)
      return false; // Skip files without absolute path.
    auto Digest = digestFile(SM, FID);
    if (!Digest)
      return false;
    auto D = ShardVersionsSnapshot.find(*AbsPath);
#ifdef _WIN32
    // Repair legacy empty shards when a TU next includes this header with
    // a different spelling. Once repaired, reuse it under either spelling.
    auto Real = F->getFileEntry().tryGetRealPathName();
    if (Real != *AbsPath && Real.equals_insensitive(*AbsPath)) {
      D = ShardVersionsSnapshot.find(Real);
      if (D != ShardVersionsSnapshot.end() && D->second.EmptySymbols) {
        ShardVersionsSnapshot.erase(D);
        return true;
      }
    }
#endif
    if (D != ShardVersionsSnapshot.end() && D->second.Digest == Digest &&
        !D->second.HadErrors)
      return false; // Skip files that haven't changed, without errors.
    return true;
  };
  IndexOpts.CollectMainFileRefs = true;

  IndexFileIn Index;
  auto Action = createStaticIndexingAction(
      IndexOpts, [&](IndexFileIn Result) { Index = std::move(Result); });

  // We're going to run clang here, and it could potentially crash.
  // We could use CrashRecoveryContext to try to make indexing crashes nonfatal,
  // but the leaky "recovery" is pretty scary too in a long-running process.
  // If crashes are a real problem, maybe we should fork a child process.

  const FrontendInputFile &Input = Clang->getFrontendOpts().Inputs.front();
  if (!Action->BeginSourceFile(*Clang, Input))
    return error("BeginSourceFile() failed");
  if (llvm::Error Err = Action->Execute())
    return Err;

  // An import doesn't fire InclusionDirective. Record the actual interface
  // chosen by Clang, including an implementation unit's implicit import.
  std::vector<std::pair<std::string, FileDigest>> Imports;
  if (Modules) {
    if (auto Reader = Clang->getASTReader()) {
      auto &SM = Clang->getSourceManager();
      for (const auto &MF : Reader->getModuleManager()) {
        if (!MF.isModule() || !MF.isDirectlyImported() ||
            MF.OriginalSourceFileID.isInvalid())
          continue;
        auto File = SM.getFileEntryRefForID(MF.OriginalSourceFileID);
        if (!File || File->getFileEntry().tryGetRealPathName().empty())
          continue;
        if (auto Hash = digestFile(SM, MF.OriginalSourceFileID))
          Imports.emplace_back(
              URI::create(File->getFileEntry().tryGetRealPathName()).toString(),
              *Hash);
      }
    }
  }
  Action->EndSourceFile();

  Index.Cmd = Inputs.CompileCommand;
  assert(Index.Symbols && Index.Refs && Index.Sources &&
         "Symbols, Refs and Sources must be set.");
  if (!Imports.empty()) {
    auto &Graph = *Index.Sources;
    auto Main = llvm::find_if(Graph, [](const auto &Entry) {
      return Entry.second.Flags & IncludeGraphNode::SourceFlag::IsTU;
    });
    if (Main != Graph.end()) {
      auto &Edges = Main->second.DirectIncludes;
      for (const auto &[Name, Hash] : Imports) {
        auto &Entry = *Graph.try_emplace(Name).first;
        Entry.second.URI = Entry.getKey();
        Entry.second.Digest = Hash;
        Edges.push_back(Entry.getKey());
      }
    }
  }

  log("Indexed {0} ({1} symbols, {2} refs, {3} files)",
      Inputs.CompileCommand.Filename, Index.Symbols->size(),
      Index.Refs->numRefs(), Index.Sources->size());
  SPAN_ATTACH(Tracer, "symbols", int(Index.Symbols->size()));
  SPAN_ATTACH(Tracer, "refs", int(Index.Refs->numRefs()));
  SPAN_ATTACH(Tracer, "sources", int(Index.Sources->size()));

  bool HadErrors = Clang->hasDiagnostics() &&
                   Clang->getDiagnostics().hasUncompilableErrorOccurred();
  if (HadErrors) {
    log("Failed to compile {0}, index may be incomplete", AbsolutePath);
    for (auto &It : *Index.Sources)
      if (It.second.Flags & IncludeGraphNode::SourceFlag::IsTU)
        It.second.Flags |= IncludeGraphNode::SourceFlag::HadErrors;
  }
  {
    std::lock_guard<std::mutex> Publish(PublishMu);
    // The AST may have been built across a save. Recheck its disk view
    // before publishing, including dependencies newly discovered by this TU.
    auto Disk = TFS.view(std::nullopt);
    for (const auto &Entry : *Index.Sources) {
      auto File = URI::resolve(Entry.first(), AbsolutePath);
      if (!File) {
        llvm::consumeError(File.takeError());
        continue;
      }
      if (Started == Revision.load() && *File != AbsolutePath)
        continue;
      auto Now = Disk->getBufferForFile(*File);
      if (!Now || digest((*Now)->getBuffer()) != Entry.second.Digest) {
        if (Disk->exists(AbsolutePath) && Started != Revision.load())
          Queue.push(indexFileTask(AbsolutePath.str().str(), Variant.str()));
        return error("Inputs changed during indexing");
      }
    }
    if (Variant.empty()) {
      update(AbsolutePath, std::move(Index), ShardVersionsSnapshot, HadErrors);
    } else {
      if (auto Err = IndexStorageFactory(AbsolutePath)->storeShard(Variant, Index))
        elog("Failed to write background-index variant {0}: {1}", Variant,
             std::move(Err));
      publishVariant(Variant, Variants.find(Variant)->second, std::move(Index));
    }
  }

  Rebuilder.indexedTU();
  return llvm::Error::success();
}

// Restores shards for \p MainFiles from index storage. Then checks staleness of
// those shards and returns a list of TUs that needs to be indexed to update
// staleness.
std::vector<BackgroundQueue::Task>
BackgroundIndex::loadProject(std::vector<std::string> MainFiles) {
  std::lock_guard<std::mutex> Publish(PublishMu);
  // Drop files where background indexing is disabled in config.
  if (ContextProvider)
    llvm::erase_if(MainFiles, [&](const std::string &TU) {
      // Load the config for each TU, as indexing may be selectively enabled.
      WithContext WithProvidedContext(ContextProvider(TU));
      return Config::current().Index.Background ==
             Config::BackgroundPolicy::Skip;
    });
  Rebuilder.startLoading();
  // Load shards for all of the mainfiles.
  const std::vector<LoadedShard> Result =
      loadIndexShards(MainFiles, IndexStorageFactory, CDB);
  for (const auto &File : MainFiles)
    ProjectFiles[fileKey(File)] = File;
  auto FS = TFS.view(std::nullopt);
  std::vector<Path> Stale;
  for (const auto &LS : Result) {
    const auto Key = fileKey(LS.AbsolutePath);
    if (LS.Shard && LS.Shard->Sources) {
      auto &Sources = *LS.Shard->Sources;
      auto Node = Sources.find(URI::create(LS.AbsolutePath).toString());
      if (Node != Sources.end())
        rememberEdges(Includes, LS.AbsolutePath, Node->second, Targets.get());
    }
    if (shardIsStale(LS, FS.get())) {
      Stale.push_back(Key);
      continue;
    }
    if (ProjectFiles.contains(Key)) {
      auto Cmd = CDB.getCompileCommand(LS.AbsolutePath);
      const auto &Stored = LS.Shard->Cmd;
      if (!Cmd || !Stored || !LS.Shard->HasMemberSection ||
          Cmd->Directory != Stored->Directory ||
          Cmd->CommandLine != Stored->CommandLine)
        Stale.push_back(Key);
    }
  }
  auto Dirty = affected(Includes, std::move(Stale));
  size_t LoadedShards = 0;
  {
    // Update in-memory state.
    std::lock_guard<std::mutex> Lock(ShardVersionsMu);
    for (auto &LS : Result) {
      if (!LS.Shard || Dirty.contains(fileKey(LS.AbsolutePath))) {
        MemberShards.erase(LS.AbsolutePath);
        continue;
      }
      auto SS =
          LS.Shard->Symbols
              ? std::make_unique<SymbolSlab>(std::move(*LS.Shard->Symbols))
              : nullptr;
      auto RS = LS.Shard->Refs
                    ? std::make_unique<RefSlab>(std::move(*LS.Shard->Refs))
                    : nullptr;
      auto RelS =
          LS.Shard->Relations
              ? std::make_unique<RelationSlab>(std::move(*LS.Shard->Relations))
              : nullptr;
      ShardVersion &SV = ShardVersions[LS.AbsolutePath];
      SV.Digest = LS.Digest;
      SV.HadErrors = LS.HadErrors;
      SV.EmptySymbols = !SS || SS->empty();
      if (!LS.Shard->Members.empty())
        MemberShards[LS.AbsolutePath] = std::move(LS.Shard->Members);
      ++LoadedShards;

      IndexedSymbols.update(URI::create(LS.AbsolutePath).toString(),
                            std::move(SS), std::move(RS), std::move(RelS),
                            LS.CountReferences);
    }
  }
  // Use the same queue and worker budget for every target. Only TUs with
  // more than one command need additional storage or extra work.
  std::vector<BackgroundQueue::Task> Tasks;
  for (const auto &File : MainFiles) {
    for (auto &Cmd : CDB.additionalCommands(File)) {
      std::string Identity = Cmd.Directory;
      for (const auto &Arg : Cmd.CommandLine) {
        Identity.push_back('\0');
        Identity.append(Arg);
      }
      std::string Key = File + "." + llvm::toHex(digest(Identity));
      auto &Info = Variants[Key];
      Info.File = File;
      Info.Command = std::move(Cmd);
      if (restoreVariant(Key, Info))
        ++LoadedShards;
      else if (FS->exists(File))
        Tasks.push_back(indexFileTask(File, Key));
    }
  }
  Rebuilder.loadedShard(LoadedShards);
  Rebuilder.doneLoading();

  llvm::erase_if(MainFiles, [&](const Path &File) {
    return !Dirty.contains(fileKey(File)) || !FS->exists(File);
  });
  log("Project index: restored {0} shards, scheduling {1} TUs "
      "({2} sources, {3} additional target contexts)",
      LoadedShards, MainFiles.size() + Tasks.size(), ProjectFiles.size(),
      Variants.size());
  // Publish the entire heap at once. Secondary contexts must not start
  // before the shared interfaces have entered the queue.
  Tasks.reserve(Tasks.size() + MainFiles.size());
  for (auto &File : MainFiles)
    Tasks.push_back(indexFileTask(std::move(File)));
  if (!Targets)
    std::shuffle(Tasks.begin(), Tasks.end(),
                 std::mt19937(std::random_device{}()));
  return Tasks;
}

void BackgroundIndex::profile(MemoryTree &MT) const {
  IndexedSymbols.profile(MT.child("slabs"));
  // We don't want to mix memory used by index and symbols, so call base class.
  MT.child("index").addUsage(SwapIndex::estimateMemoryUsage());
}
} // namespace clangd
} // namespace clang
