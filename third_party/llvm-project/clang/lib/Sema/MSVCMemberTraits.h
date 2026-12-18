//===- MSVCMemberTraits.h - Microsoft member pointer traits -----*- C++ -*-===//
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
#ifndef LLVM_CLANG_LIB_SEMA_MSVCMEMBERTRAITS_H
#define LLVM_CLANG_LIB_SEMA_MSVCMEMBERTRAITS_H

#include "clang/Sema/Ownership.h"

namespace clang {
class Sema;
class UnresolvedLookupExpr;
class SourceLocation;
ExprResult buildMSMemberTrait(Sema &S, UnresolvedLookupExpr *Fn,
                              MultiExprArg Args, SourceLocation RParen);
} // namespace clang

#endif
