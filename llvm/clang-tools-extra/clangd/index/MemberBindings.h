//===--- MemberBindings.h - Instantiated member uses -------------*- C++-*-===//
//
// Part of the LLVM Project, under the Apache License v2.0 with LLVM Exceptions.
// See https://llvm.org/LICENSE.txt for license information.
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
//
//===----------------------------------------------------------------------===//

#ifndef LLVM_CLANG_TOOLS_EXTRA_CLANGD_INDEX_MEMBERBINDINGS_H
#define LLVM_CLANG_TOOLS_EXTRA_CLANGD_INDEX_MEMBERBINDINGS_H

#include "index/SymbolID.h"
#include <memory>
#include <string>
#include <vector>

namespace clang {
class ASTConsumer;
namespace clangd {

// The use may be in a module interface, but the instantiation belongs to
// the consuming TU. Keep these separate from ordinary, spelled index refs.
struct InstantiatedMember {
  std::string File, Name, Target;
  unsigned Offset, Line, Column;
  SymbolID Method;
};

std::unique_ptr<ASTConsumer>
trackInstantiatedMembers(std::unique_ptr<ASTConsumer> Consumer,
                         std::vector<InstantiatedMember> &Members);

} // namespace clangd
} // namespace clang
#endif
