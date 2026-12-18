//===----- yvals_core.h - Internal MSVC STL core header -------------------===//
//
// Part of the LLVM Project, under the Apache License v2.0 with LLVM Exceptions.
// See https://llvm.org/LICENSE.txt for license information.
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
//
//===----------------------------------------------------------------------===//

// Only include this if we are aiming for MSVC compatibility.
#ifndef _MSC_VER
#include_next <yvals_core.h>
#else

#ifndef __clang_yvals_core_h
#define __clang_yvals_core_h

#include_next <yvals_core.h>

#ifdef _STL_INTRIN_HEADER
#undef _STL_INTRIN_HEADER
#define _STL_INTRIN_HEADER <intrin0.h>
#endif

// MSVC STL 14.51 introduced both P2255 and P2590. The latter's declarations
// in <memory> are gated on this macro even when the frontend can parse them.
#if _HAS_CXX23 && defined(__cpp_lib_reference_from_temporary) &&             \
    !defined(__cpp_lib_start_lifetime_as) && !defined(__EDG__) &&          \
    __has_builtin(__builtin_start_lifetime_as) &&                           \
    __has_builtin(__builtin_start_lifetime_as_array)
#define __cpp_lib_start_lifetime_as 202207L
#endif

// P0466: MSVC STL still suppresses both macros and the two member-pointer
// functions for Clang (LLVM-48860). Defer to the STL once it provides them.
#if _HAS_CXX20 && _MSVC_STL_VERSION >= 145 &&                            \
    !defined(__cpp_lib_is_layout_compatible) &&                           \
    !defined(__cpp_lib_is_pointer_interconvertible) &&                    \
    __has_builtin(__is_layout_compatible) &&                               \
    __has_builtin(__is_pointer_interconvertible_base_of) &&                \
    __has_builtin(__is_pointer_interconvertible_with_class) &&             \
    __has_builtin(__is_corresponding_member)
#define __CLANG_MSVC_MEMBER_TRAITS 1
#define __cpp_lib_is_layout_compatible 201907L
#define __cpp_lib_is_pointer_interconvertible 201907L
#endif

// The 14.5x STL ships std.ixx and std.compat.ixx, but its <version> still
// excludes Clang even when building the native module interfaces.
#if _HAS_CXX20 && defined(__cpp_modules) && _MSVC_STL_VERSION >= 145 &&    \
    !defined(__cpp_lib_modules) && !defined(__EDG__)
#define __cpp_lib_modules 202207L
#endif

#endif
#endif
