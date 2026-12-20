//===--- IndexAction.cpp -----------------------------------------*- C++-*-===//
//
// Part of the LLVM Project, under the Apache License v2.0 with LLVM Exceptions.
// See https://llvm.org/LICENSE.txt for license information.
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
//
//===----------------------------------------------------------------------===//

#include "IndexAction.h"
#include "AST.h"
#include "Headers.h"
#include "SourceCode.h"
#include "clang-include-cleaner/Record.h"
#include "index/Relation.h"
#include "index/Serialization.h"
#include "index/SymbolCollector.h"
#include "index/SymbolOrigin.h"
#include "clang/AST/ASTConsumer.h"
#include "clang/AST/ASTContext.h"
#include "clang/AST/ASTMutationListener.h"
#include "clang/AST/DeclTemplate.h"
#include "clang/AST/DynamicRecursiveASTVisitor.h"
#include "clang/AST/ExprCXX.h"
#include "clang/AST/TypeLoc.h"
#include "clang/Basic/SourceLocation.h"
#include "clang/Basic/SourceManager.h"
#include "clang/Frontend/CompilerInstance.h"
#include "clang/Frontend/FrontendAction.h"
#include "clang/Frontend/MultiplexConsumer.h"
#include "clang/Index/IndexingAction.h"
#include "clang/Index/IndexingOptions.h"
#include <functional>
#include <memory>
#include <optional>
#include <utility>

namespace clang {
namespace clangd {
namespace {

std::optional<std::string> toURI(OptionalFileEntryRef File) {
  if (!File)
    return std::nullopt;
  auto AbsolutePath = File->getFileEntry().tryGetRealPathName();
  if (AbsolutePath.empty())
    return std::nullopt;
  return URI::create(AbsolutePath).toString();
}

// Only traverse bodies Sema has actually instantiated. In particular, never
// force instantiation of unused functions or visit the discarded arm of an
// if constexpr in the template pattern.
class MemberCollector final : public ASTConsumer,
                              public ASTMutationListener,
                              public ConstDynamicRecursiveASTVisitor {
public:
  explicit MemberCollector(std::vector<InstantiatedMember> &Out) : Out(Out) {}
  ASTMutationListener *GetASTMutationListener() override { return this; }

  // The declaration shard of an included template can be up to date while
  // this TU instantiates it with different arguments. Keep just those bodies
  // available for Sema, without forcing any new instantiations.
  bool shouldSkipFunctionBody(Decl *D) override {
    const auto *FD = D->getAsFunction();
    return !FD || !FD->isDependentContext() || !interesting(FD);
  }

  void FunctionDefinitionInstantiated(const FunctionDecl *D) override {
    if (interesting(D) && D->doesThisDeclarationHaveABody())
      TraverseStmt(D->getBody());
  }

  void HandleTagDeclDefinition(TagDecl *D) override {
    if (!isa<ClassTemplateSpecializationDecl>(D) || !interesting(D))
      return;
    for (const auto *Child : D->decls())
      if (const auto *Alias = dyn_cast<TypedefNameDecl>(Child))
        if (auto *TSI = Alias->getTypeSourceInfo())
          TraverseTypeLoc(TSI->getTypeLoc());
  }

  bool VisitMemberExpr(const MemberExpr *E) override {
    record(E->getMemberLoc(), E->getMemberDecl());
    return true;
  }

  // After substitution T::member can be a static member, an enumerator
  // or the operand of a pointer-to-member expression. None is a MemberExpr.
  bool VisitDeclRefExpr(const DeclRefExpr *E) override {
    const auto *D = E->getDecl();
    if (E->hasQualifier() && (D->getDeclContext()->isRecord() ||
                              isa<EnumDecl>(D->getDeclContext())))
      record(E->getLocation(), D);
    return true;
  }

  // TreeTransform retains the name location of 'typename T::type' on
  // the resolved TypeLoc. Record the written alias, not its underlying type.
  bool VisitTypedefTypeLoc(TypedefTypeLoc TL) override {
    auto *D = TL.getTypePtr()->getDecl();
    if (TL.getQualifierLoc() && D->getDeclContext()->isRecord())
      record(TL.getNameLoc(), D);
    return true;
  }

  bool VisitTagTypeLoc(TagTypeLoc TL) override {
    if (TL.getQualifierLoc() && TL.getDecl()->getDeclContext()->isRecord())
      record(TL.getNameLoc(), TL.getDecl());
    return true;
  }

  bool VisitDesignatedInitExpr(const DesignatedInitExpr *E) override {
    for (const auto &D : E->designators())
      if (D.isFieldDesignator())
        record(D.getFieldLoc(), D.getFieldDecl());
    return true;
  }

private:
  bool interesting(const Decl *D) {
    const auto &SM = D->getASTContext().getSourceManager();
    return !D->isInvalidDecl() && D->getLocation().isValid() &&
           !SM.isInSystemHeader(D->getLocation());
  }

  void record(SourceLocation Use, const NamedDecl *D) {
    if (!D || !D->getIdentifier() || D->isInvalidDecl() || Use.isInvalid())
      return;
    auto &SM = D->getASTContext().getSourceManager();
    if (Use.isMacroID() && !SM.isMacroArgExpansion(Use))
      return;
    Use = SM.getSpellingLoc(Use);
    auto Decl = nameLocation(*D, SM);
    if (Decl.isInvalid() || SM.isInSystemHeader(Use))
      return;
    Decl = SM.getSpellingLoc(Decl);
    // The same expression may be instantiated hundreds of times. Only
    // distinct declaration locations provide new navigation information.
    if (!Seen.insert({Use, Decl}).second)
      return;
    auto From = SM.getFileEntryRefForID(SM.getFileID(Use));
    auto To = SM.getFileEntryRefForID(SM.getFileID(Decl));
    if (!From || !To)
      return;
    auto File = From->getFileEntry().tryGetRealPathName();
    auto Target = To->getFileEntry().tryGetRealPathName();
    if (File.empty() || Target.empty())
      return;
    auto P = sourceLocToPosition(SM, Decl);
    SymbolID Method;
    if (const auto *F = dyn_cast<CXXMethodDecl>(D))
      if (!F->doesThisDeclarationHaveABody() && !F->isInAnonymousNamespace())
        Method = getSymbolID(F);
    Out.push_back({File.str(), D->getName().str(), Target.str(),
                   SM.getFileOffset(Use), unsigned(P.line),
                   unsigned(P.character), Method});
  }
  std::vector<InstantiatedMember> &Out;
  llvm::DenseSet<std::pair<SourceLocation, SourceLocation>> Seen;
};

// Collects the nodes and edges of include graph during indexing action.
// Important: The graph generated by those callbacks might contain cycles and
// self edges.
struct IncludeGraphCollector : public PPCallbacks {
public:
  IncludeGraphCollector(const SourceManager &SM, IncludeGraph &IG)
      : SM(SM), IG(IG) {}

  // Populates everything except direct includes for a node, which represents
  // edges in the include graph and populated in inclusion directive.
  // We cannot populate the fields in InclusionDirective because it does not
  // have access to the contents of the included file.
  void FileChanged(SourceLocation Loc, FileChangeReason Reason,
                   SrcMgr::CharacteristicKind FileType,
                   FileID PrevFID) override {
    // We only need to process each file once. So we don't care about anything
    // but entries.
    if (Reason != FileChangeReason::EnterFile)
      return;

    const auto FileID = SM.getFileID(Loc);
    auto File = SM.getFileEntryRefForID(FileID);
    auto URI = toURI(File);
    if (!URI)
      return;
    auto I = IG.try_emplace(*URI).first;

    auto &Node = I->getValue();
    // Node has already been populated.
    if (Node.URI.data() == I->getKeyData()) {
#ifndef NDEBUG
      auto Digest = digestFile(SM, FileID);
      assert(Digest && Node.Digest == *Digest &&
             "Same file, different digest?");
#endif
      return;
    }
    if (auto Digest = digestFile(SM, FileID))
      Node.Digest = std::move(*Digest);
    if (FileID == SM.getMainFileID())
      Node.Flags |= IncludeGraphNode::SourceFlag::IsTU;
    Node.URI = I->getKey();
  }

  // Add edges from including files to includes.
  void InclusionDirective(SourceLocation HashLoc, const Token &IncludeTok,
                          llvm::StringRef FileName, bool IsAngled,
                          CharSourceRange FilenameRange,
                          OptionalFileEntryRef File, llvm::StringRef SearchPath,
                          llvm::StringRef RelativePath,
                          const Module *SuggestedModule, bool ModuleImported,
                          SrcMgr::CharacteristicKind FileType) override {
    auto IncludeURI = toURI(File);
    if (!IncludeURI)
      return;

    auto IncludingURI = toURI(SM.getFileEntryRefForID(SM.getFileID(HashLoc)));
    if (!IncludingURI)
      return;

    auto NodeForInclude = IG.try_emplace(*IncludeURI).first->getKey();
    auto NodeForIncluding = IG.try_emplace(*IncludingURI);

    NodeForIncluding.first->getValue().DirectIncludes.push_back(NodeForInclude);
  }

  // Sanity check to ensure we have already populated a skipped file.
  void FileSkipped(const FileEntryRef &SkippedFile, const Token &FilenameTok,
                   SrcMgr::CharacteristicKind FileType) override {
#ifndef NDEBUG
    auto URI = toURI(SkippedFile);
    if (!URI)
      return;
    auto I = IG.try_emplace(*URI);
    assert(!I.second && "File inserted for the first time on skip.");
    assert(I.first->getKeyData() == I.first->getValue().URI.data() &&
           "Node have not been populated yet");
#endif
  }

private:
  const SourceManager &SM;
  IncludeGraph &IG;
};

// Wraps the index action and reports index data after each translation unit.
class IndexAction : public ASTFrontendAction {
public:
  IndexAction(std::shared_ptr<SymbolCollector> C,
              std::unique_ptr<include_cleaner::PragmaIncludes> PI,
              const index::IndexingOptions &Opts,
              std::function<void(IndexFileIn)> IndexContentsCallback)
      : IndexContentsCallback(IndexContentsCallback), Collector(C),
        PI(std::move(PI)), Opts(Opts) {
    this->Opts.ShouldTraverseDecl = [this](const Decl *D) {
      // Many operations performed during indexing is linear in terms of depth
      // of the decl (USR generation, name lookups, figuring out role of a
      // reference are some examples). Since we index all the decls nested
      // inside, it becomes quadratic. So we give up on nested symbols.
      if (isDeeplyNested(D))
        return false;
      // If D is a likely forwarding function we need the body to index indirect
      // constructor calls (e.g. `make_unique`)
      if (auto *FT = llvm::dyn_cast<clang::FunctionTemplateDecl>(D);
          FT && isLikelyForwardingFunction(FT))
        return true;
      auto &SM = D->getASTContext().getSourceManager();
      auto FID = SM.getFileID(SM.getExpansionLoc(D->getLocation()));
      if (!FID.isValid())
        return true;
      return Collector->shouldIndexFile(FID);
    };
  }

  std::unique_ptr<ASTConsumer>
  CreateASTConsumer(CompilerInstance &CI, llvm::StringRef InFile) override {
    PI->record(CI.getPreprocessor());
    CI.getPreprocessor().addPPCallbacks(
        std::make_unique<IncludeGraphCollector>(CI.getSourceManager(), IG));

    return trackInstantiatedMembers(index::createIndexingASTConsumer(
                                        Collector, Opts, CI.getPreprocessorPtr()),
                                    Members);
  }

  bool BeginInvocation(CompilerInstance &CI) override {
    // We want all comments, not just the doxygen ones.
    CI.getLangOpts().CommentOpts.ParseAllComments = true;
    CI.getLangOpts().RetainCommentsFromSystemHeaders = true;
    // Index the whole file even if there are warnings and -Werror is set.
    // Avoids some analyses too. Set in two places as we're late to the party.
    CI.getDiagnosticOpts().IgnoreWarnings = true;
    CI.getDiagnostics().setIgnoreAllWarnings(true);
    // Instruct the parser to ask our ASTConsumer if it should skip function
    // bodies. The ASTConsumer will take care of skipping only functions inside
    // the files that we have already processed.
    CI.getFrontendOpts().SkipFunctionBodies = true;
    return true;
  }

  void EndSourceFileAction() override {
    IndexFileIn Result;
    llvm::sort(Members, [](const auto &A, const auto &B) {
      return A.Offset < B.Offset;
    });
    Result.Members = std::move(Members);
    Result.Symbols = Collector->takeSymbols();
    Result.Refs = Collector->takeRefs();
    Result.Relations = Collector->takeRelations();
#ifndef NDEBUG
      // This checks if all nodes are initialized.
      for (const auto &Node : IG)
        assert(Node.getKeyData() == Node.getValue().URI.data());
#endif
      Result.Sources = std::move(IG);
      IndexContentsCallback(std::move(Result));
  }

private:
  std::function<void(IndexFileIn)> IndexContentsCallback;
  std::shared_ptr<SymbolCollector> Collector;
  std::unique_ptr<include_cleaner::PragmaIncludes> PI;
  index::IndexingOptions Opts;
  IncludeGraph IG;
  std::vector<InstantiatedMember> Members;
};

} // namespace

std::unique_ptr<ASTConsumer>
trackInstantiatedMembers(std::unique_ptr<ASTConsumer> Consumer,
                         std::vector<InstantiatedMember> &Members) {
  std::vector<std::unique_ptr<ASTConsumer>> Consumers;
  Consumers.push_back(std::move(Consumer));
  Consumers.push_back(std::make_unique<MemberCollector>(Members));
  return std::make_unique<MultiplexConsumer>(std::move(Consumers));
}

std::unique_ptr<FrontendAction> createStaticIndexingAction(
    SymbolCollector::Options Opts,
    std::function<void(IndexFileIn)> IndexContentsCallback) {
  index::IndexingOptions IndexOpts;
  IndexOpts.SystemSymbolFilter =
      index::IndexingOptions::SystemSymbolFilterKind::All;
  // We index function-local classes and its member functions only.
  IndexOpts.IndexFunctionLocals = true;
  // We need to delay indexing so instantiations of function bodies become
  // available, this is so we can find constructor calls through `make_unique`.
  IndexOpts.DeferIndexingToEndOfTranslationUnit = true;
  Opts.CollectIncludePath = true;
  if (Opts.Origin == SymbolOrigin::Unknown)
    Opts.Origin = SymbolOrigin::Static;
  Opts.StoreAllDocumentation = false;
  Opts.RefFilter = RefKind::All;
  Opts.RefsInHeaders = true;
  auto PragmaIncludes = std::make_unique<include_cleaner::PragmaIncludes>();
  Opts.PragmaIncludes = PragmaIncludes.get();
  return std::make_unique<IndexAction>(std::make_shared<SymbolCollector>(Opts),
                                       std::move(PragmaIncludes), IndexOpts,
                                       IndexContentsCallback);
}

} // namespace clangd
} // namespace clang
