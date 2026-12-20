//===--- ProjectTargets.h - Per-target navigation scopes ---------*- C++-*-===//
//
// Part of the LLVM Project, under the Apache License v2.0 with LLVM Exceptions.
// See https://llvm.org/LICENSE.txt for license information.
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
//
//===----------------------------------------------------------------------===//

#ifndef LLVM_CLANG_TOOLS_EXTRA_CLANGD_PROJECTTARGETS_H
#define LLVM_CLANG_TOOLS_EXTRA_CLANGD_PROJECTTARGETS_H

#include "URI.h"
#include "support/Path.h"
#include "llvm/ADT/StringMap.h"
#include "llvm/ADT/StringSet.h"
#include "llvm/ADT/STLExtras.h"
#include "llvm/Support/JSON.h"
#include "llvm/Support/Path.h"
#include <memory>
#include <mutex>
#include <utility>
#include <vector>

namespace clang::clangd {

// Immutable for one CDB generation. Keep a shared library's files in one
// node, even when many executables link it. The adapter supplies direct
// edges, never a copy of the entire index per target.
class ProjectTargets {
public:
  struct Target {
    std::vector<std::string> URIs;
    std::vector<unsigned> Dependencies;
    std::vector<unsigned> Dependents;
  };
  using Scope = std::vector<unsigned>;
  // Only clients which do not consume diagnostics/completion may defer parsing.
  bool NavigationOnly = false;

  static std::shared_ptr<const ProjectTargets> parse(llvm::StringRef Data) {
    auto Value = llvm::json::parse(Data);
    if (!Value) {
      llvm::consumeError(Value.takeError());
      return {};
    }
    auto *Graph = Value->getAsObject();
    auto *Groups = Graph ? Graph->getArray("targets") : nullptr;
    if (!Groups)
      return {};
    auto Result = std::make_shared<ProjectTargets>();
    Result->NavigationOnly = Graph->getBoolean("navigationOnly").value_or(false);
    for (const auto &Entry : *Groups) {
      auto *Group = Entry.getAsObject();
      if (!Group)
        return {};
      const auto *Files = Group->getArray("files");
      const auto *Deps = Group->getArray("dependencies");
      if (!Files || !Deps)
        return {};
      unsigned ID = Result->Nodes.size();
      Target &Node = Result->Nodes.emplace_back();
      for (auto &F : *Files) {
        auto File = F.getAsString();
        if (!File || !llvm::sys::path::is_absolute(*File))
          return {};
        Result->Owners[key(*File)].push_back(ID);
        Node.URIs.push_back(URI::create(*File).toString());
      }
      for (auto &D : *Deps) {
        auto Index = D.getAsInteger();
        if (!Index || *Index < 0 || static_cast<uint64_t>(*Index) >= Groups->size())
          return {};
        Node.Dependencies.push_back(*Index);
      }
    }
    for (unsigned ID = 0; ID < Result->Nodes.size(); ++ID)
      for (unsigned Dep : Result->Nodes[ID].Dependencies)
        Result->Nodes[Dep].Dependents.push_back(ID);
    if (auto *Imports = Graph->getArray("imports")) {
      for (const auto &Entry : *Imports) {
        const auto *Row = Entry.getAsArray();
        if (!Row || Row->size() != 3)
          return {};
        auto File = (*Row)[0].getAsString(), Name = (*Row)[1].getAsString(),
             Provider = (*Row)[2].getAsString();
        if (!File || !Name || !Provider || !Result->Owners.contains(key(*Provider)))
          return {};
        auto ProviderKey = key(*Provider);
        // Lookup is case-insensitive on Windows, but the module's source URI
        // must have exactly the same spelling as its on-disk index shard.
        if (Result->Imports[key(*File)].try_emplace(*Name, Provider->str()).second)
          ++Result->Consumers[ProviderKey];
      }
    }
    return Result;
  }

  static std::string key(PathRef File) {
    auto Native = llvm::sys::path::native(File);
#ifdef _WIN32
    return llvm::StringRef(Native).lower();
#else
    return Native;
#endif
  }

  // Direct owners precede libraries. A shared header can have several owners.
  Scope owners(PathRef File) const { return Owners.lookup(key(File)); }
  Scope dependencies(const Scope &Roots) const {
    return reachable(Roots, &Target::Dependencies);
  }
  Scope dependents(const Scope &Roots) const {
    return reachable(Roots, &Target::Dependents);
  }

  bool contains(const Scope &ScopeIDs, PathRef File) const {
    auto It = Owners.find(key(File));
    if (It == Owners.end())
      return false;
    for (unsigned ID : It->second)
      if (llvm::is_contained(ScopeIDs, ID))
        return true;
    return false;
  }

  const Target &target(unsigned ID) const { return Nodes[ID]; }
  size_t size() const { return Nodes.size(); }

  // The target graph is immutable, but the preprocessor's include graph is
  // filled from shards and replaced as TUs are reindexed. Keep actual command
  // paths (including case) separately from normalized lookup keys.
  void registerCommands(llvm::ArrayRef<Path> Files) const {
    std::lock_guard<std::mutex> Lock(IncludesMu);
    for (const auto &File : Files)
      Commands[key(File)] = File;
  }

  void replaceIncludes(PathRef File, llvm::ArrayRef<Path> Before,
                       llvm::ArrayRef<Path> After) const {
    if (Before == After)
      return;
    auto Parent = key(File);
    std::lock_guard<std::mutex> Lock(IncludesMu);
    for (const auto &Header : Before) {
      auto It = Parents.find(key(Header));
      if (It != Parents.end()) {
        It->second.erase(Parent);
        if (It->second.empty())
          Parents.erase(It);
      }
    }
    for (const auto &Header : After)
      Parents[key(Header)].insert(Parent);
  }

  // Keep all nearest translation units. A shared fragment can have a
  // common binding even when it has no single safe compile command.
  std::vector<Path> includers(PathRef File) const {
    auto Local = owners(File);
    std::lock_guard<std::mutex> Lock(IncludesMu);
    std::vector<Path> Work{key(File)};
    if (Commands.contains(Work.front()))
      return {};
    llvm::StringSet<> Seen;
    Seen.insert(Work.front());
    std::vector<Path> Result;
    for (size_t I = 0; I < Work.size();) {
      size_t End = Work.size();
      for (; I < End; ++I) {
        auto It = Parents.find(Work[I]);
        if (It == Parents.end())
          continue;
        for (auto &Parent : It->second) {
          auto K = Parent.first();
          if (!Seen.insert(K).second)
            continue;
          auto Cmd = Commands.find(K);
          if (Cmd == Commands.end()) {
            Work.push_back(K.str());
            continue;
          }
          if (!Local.empty() && !contains(Local, K))
            continue;
          Result.push_back(Cmd->second);
        }
      }
      if (!Result.empty())
        break;
    }
    llvm::sort(Result);
    return Result;
  }

  Path includer(PathRef File) const {
    auto Mains = includers(File);
    if (Mains.empty())
      return {};
    auto First = owners(Mains.front());
    for (const auto &Main : Mains)
      if (owners(Main) != First)
        return {};
    return Mains.front();
  }

  // Index widely shared interfaces first, then start expensive consumers
  // early enough for smaller TUs to fill the other workers' remaining time.
  std::pair<unsigned, unsigned> indexRank(PathRef File) const {
    auto K = key(File);
    auto It = Imports.find(K);
    return {Consumers.lookup(K),
            It == Imports.end() ? 0u : unsigned(It->second.size())};
  }

  // CMake's per-source module map wins over a name-only lookup.
  llvm::StringRef provider(PathRef File, llvm::StringRef Name) const {
    auto It = Imports.find(key(File));
    if (It == Imports.end())
      return {};
    auto Match = It->second.find(Name);
    if (Match == It->second.end())
      return {};
    return Match->second;
  }

private:
  Scope reachable(const Scope &Roots, Scope Target::*Edges) const {
    Scope All = Roots;
    std::vector<bool> Seen(Nodes.size());
    for (unsigned ID : Roots)
      Seen[ID] = true;
    for (size_t I = 0; I < All.size(); ++I)
      for (unsigned D : Nodes[All[I]].*Edges)
        if (!Seen[D]) {
          Seen[D] = true;
          All.push_back(D);
        }
    return Scope(All.begin() + Roots.size(), All.end());
  }

  std::vector<Target> Nodes;
  mutable std::mutex IncludesMu;
  mutable llvm::StringMap<Path> Commands;
  mutable llvm::StringMap<llvm::StringSet<>> Parents;
  llvm::StringMap<Scope> Owners;
  llvm::StringMap<unsigned> Consumers;
  llvm::StringMap<llvm::StringMap<std::string>> Imports;
};

} // namespace clang::clangd
#endif
