//===------------------ ProjectModules.h -------------------------*- C++-*-===//
//
// Part of the LLVM Project, under the Apache License v2.0 with LLVM Exceptions.
// See https://llvm.org/LICENSE.txt for license information.
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
//
//===----------------------------------------------------------------------===//

#ifndef LLVM_CLANG_TOOLS_EXTRA_CLANGD_PROJECTMODULES_H
#define LLVM_CLANG_TOOLS_EXTRA_CLANGD_PROJECTMODULES_H

#include "support/Function.h"
#include "support/Path.h"
#include "support/ThreadsafeFS.h"
#include "clang/Tooling/CompilationDatabase.h"
#include "llvm/ADT/StringMap.h"

#include <memory>
#include <mutex>

namespace clang {
namespace clangd {

/// An interface to query the modules information in the project.
/// Users should get instances of `ProjectModules` from
/// `GlobalCompilationDatabase::getProjectModules(PathRef)`.
///
/// Currently, the modules information includes:
/// - Given a source file, what are the required modules.
/// - Given a module name and a required source file, what is
///   the corresponding source file.
///
/// Note that there can be multiple source files declaring the same module
/// in a valid project. Although the language specification requires that
/// every module unit's name must be unique in valid program, there can be
/// multiple program in a project. And it is technically valid if these program
/// doesn't interfere with each other.
///
/// A module name should be in the format:
/// `<primary-module-name>[:partition-name]`. So module names covers partitions.
class ProjectModules {
public:
  enum class ModuleNameState {
    Unknown,
    Unique,
    Multiple,
  };

  using CommandMangler =
      llvm::unique_function<void(tooling::CompileCommand &, PathRef) const>;

  virtual std::vector<std::string> getRequiredModules(PathRef File) = 0;
  virtual std::string getModuleNameForSource(PathRef File) = 0;
  virtual std::string getSourceForModuleName(llvm::StringRef ModuleName,
                                             PathRef RequiredSrcFile) = 0;
  virtual ModuleNameState getModuleNameState(llvm::StringRef ModuleName) {
    return ModuleNameState::Unknown;
  }

  virtual void setCommandMangler(CommandMangler Mangler) {}

  virtual ~ProjectModules() = default;
};

// One generation of the selected project database. Never share scan results
// between projects or across file change notifications.
struct ProjectModuleScans {
  struct Result {
    std::optional<std::string> ModuleName;
    std::vector<std::string> RequiredModules;
  };
  std::mutex Mu;
  llvm::StringMap<Result> Results;
};

// Scan exactly this editor snapshot, without publishing it to the on-disk
// project scan cache. The command is already adjusted by the scheduler.
std::optional<std::vector<std::string>>
scanDraftModules(const tooling::CompileCommand &Cmd, PathRef File,
                 llvm::StringRef Contents, const ThreadsafeFS &TFS);

/// Providing modules information for the project by scanning every file.
std::unique_ptr<ProjectModules> getProjectModules(
    std::shared_ptr<const clang::tooling::CompilationDatabase> CDB,
    const ThreadsafeFS &TFS, std::shared_ptr<ProjectModuleScans> Scans = {});

} // namespace clangd
} // namespace clang

#endif
