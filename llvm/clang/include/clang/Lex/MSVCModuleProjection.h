//===--- MSVCModuleProjection.h - clangd projected MSVC inputs ---*- C++ -*-===//
//
// Part of the LLVM Project, under the Apache License v2.0 with LLVM Exceptions.
// See https://llvm.org/LICENSE.txt for license information.
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
//
//===----------------------------------------------------------------------===//

#ifndef LLVM_CLANG_LEX_MSVCMODULEPROJECTION_H
#define LLVM_CLANG_LEX_MSVCMODULEPROJECTION_H

#include "clang/Lex/Preprocessor.h"
#include "clang/Lex/PreprocessorOptions.h"

namespace clang {

// The project database marks projected cl.exe commands. A #define in a
// source file must never change parser or overload resolution behaviour.
inline bool isMSVCModuleProjection(Preprocessor &PP) {
  if (!PP.getLangOpts().MicrosoftExt || !PP.getLangOpts().MSVCCompat ||
      !PP.isMacroDefined("__KWON_MSVC_INDEX__"))
    return false;
  for (const auto &M : PP.getPreprocessorOpts().Macros)
    if (!M.second && M.first == "__KWON_MSVC_INDEX__=1")
      return true;
  return false;
}

} // namespace clang
#endif
