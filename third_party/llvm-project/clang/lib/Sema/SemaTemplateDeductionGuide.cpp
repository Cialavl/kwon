//===- SemaTemplateDeductionGude.cpp - Template Argument Deduction---------===//
//
// Part of the LLVM Project, under the Apache License v2.0 with LLVM Exceptions.
// See https://llvm.org/LICENSE.txt for license information.
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
//
//===----------------------------------------------------------------------===//
//
// This file implements deduction guides for C++ class template argument
// deduction.
//
//===----------------------------------------------------------------------===//

#include "TreeTransform.h"
#include "TypeLocBuilder.h"
#include "clang/AST/ASTConsumer.h"
#include "clang/AST/ASTContext.h"
#include "clang/AST/Decl.h"
#include "clang/AST/DeclBase.h"
#include "clang/AST/DeclCXX.h"
#include "clang/AST/DeclFriend.h"
#include "clang/AST/DeclTemplate.h"
#include "clang/AST/DeclarationName.h"
#include "clang/AST/Expr.h"
#include "clang/AST/ExprCXX.h"
#include "clang/AST/OperationKinds.h"
#include "clang/AST/TemplateBase.h"
#include "clang/AST/TemplateName.h"
#include "clang/AST/Type.h"
#include "clang/AST/TypeLoc.h"
#include "clang/Basic/LLVM.h"
#include "clang/Basic/SourceLocation.h"
#include "clang/Basic/Specifiers.h"
#include "clang/Basic/TypeTraits.h"
#include "clang/Sema/DeclSpec.h"
#include "clang/Sema/Initialization.h"
#include "clang/Sema/Lookup.h"
#include "clang/Sema/Overload.h"
#include "clang/Sema/Ownership.h"
#include "clang/Sema/Scope.h"
#include "clang/Sema/SemaInternal.h"
#include "clang/Sema/Template.h"
#include "clang/Sema/TemplateDeduction.h"
#include "llvm/ADT/ArrayRef.h"
#include "llvm/ADT/STLExtras.h"
#include "llvm/ADT/SmallVector.h"
#include "llvm/Support/Casting.h"
#include "llvm/Support/ErrorHandling.h"
#include "llvm/Support/SaveAndRestore.h"
#include <cassert>
#include <optional>
#include <utility>

using namespace clang;
using namespace sema;

namespace {

/// Return true if two associated-constraint sets are semantically equal.
static bool HaveSameAssociatedConstraints(
    Sema &SemaRef, const NamedDecl *Old, ArrayRef<AssociatedConstraint> OldACs,
    const NamedDecl *New, ArrayRef<AssociatedConstraint> NewACs) {
  if (OldACs.size() != NewACs.size())
    return false;
  if (OldACs.empty())
    return true;

  // General case: pairwise compare each associated constraint expression.
  Sema::TemplateCompareNewDeclInfo NewInfo(New);
  for (size_t I = 0, E = OldACs.size(); I != E; ++I)
    if (!SemaRef.AreConstraintExpressionsEqual(
            Old, OldACs[I].ConstraintExpr, NewInfo, NewACs[I].ConstraintExpr))
      return false;

  return true;
}

/// Tree transform to "extract" a transformed type from a class template's
/// constructor to a deduction guide.
class ExtractTypeForDeductionGuide
    : public TreeTransform<ExtractTypeForDeductionGuide> {
  llvm::SmallVectorImpl<TypedefNameDecl *> &MaterializedTypedefs;
  ClassTemplateDecl *NestedPattern;
  const MultiLevelTemplateArgumentList *OuterInstantiationArgs;
  std::optional<TemplateDeclInstantiator> TypedefNameInstantiator;

public:
  typedef TreeTransform<ExtractTypeForDeductionGuide> Base;
  ExtractTypeForDeductionGuide(
      Sema &SemaRef,
      llvm::SmallVectorImpl<TypedefNameDecl *> &MaterializedTypedefs,
      ClassTemplateDecl *NestedPattern = nullptr,
      const MultiLevelTemplateArgumentList *OuterInstantiationArgs = nullptr)
      : Base(SemaRef), MaterializedTypedefs(MaterializedTypedefs),
        NestedPattern(NestedPattern),
        OuterInstantiationArgs(OuterInstantiationArgs) {
    if (OuterInstantiationArgs)
      TypedefNameInstantiator.emplace(
          SemaRef, SemaRef.getASTContext().getTranslationUnitDecl(),
          *OuterInstantiationArgs);
  }

  TypeSourceInfo *transform(TypeSourceInfo *TSI) { return TransformType(TSI); }

  /// Returns true if it's safe to substitute \p Typedef with
  /// \p OuterInstantiationArgs.
  bool mightReferToOuterTemplateParameters(TypedefNameDecl *Typedef) {
    if (!NestedPattern)
      return false;

    static auto WalkUp = [](DeclContext *DC, DeclContext *TargetDC) {
      if (DC->Equals(TargetDC))
        return true;
      while (DC->isRecord()) {
        if (DC->Equals(TargetDC))
          return true;
        DC = DC->getParent();
      }
      return false;
    };

    if (WalkUp(Typedef->getDeclContext(), NestedPattern->getTemplatedDecl()))
      return true;
    if (WalkUp(NestedPattern->getTemplatedDecl(), Typedef->getDeclContext()))
      return true;
    return false;
  }

  QualType RebuildTemplateSpecializationType(
      ElaboratedTypeKeyword Keyword, TemplateName Template,
      SourceLocation TemplateNameLoc, TemplateArgumentListInfo &TemplateArgs) {
    if (!OuterInstantiationArgs ||
        !isa_and_present<TypeAliasTemplateDecl>(Template.getAsTemplateDecl()))
      return Base::RebuildTemplateSpecializationType(
          Keyword, Template, TemplateNameLoc, TemplateArgs);

    auto *TATD = cast<TypeAliasTemplateDecl>(Template.getAsTemplateDecl());
    auto *Pattern = TATD;
    while (Pattern->getInstantiatedFromMemberTemplate())
      Pattern = Pattern->getInstantiatedFromMemberTemplate();
    if (!mightReferToOuterTemplateParameters(Pattern->getTemplatedDecl()))
      return Base::RebuildTemplateSpecializationType(
          Keyword, Template, TemplateNameLoc, TemplateArgs);

    Decl *NewD =
        TypedefNameInstantiator->InstantiateTypeAliasTemplateDecl(TATD);
    if (!NewD)
      return QualType();

    auto *NewTATD = cast<TypeAliasTemplateDecl>(NewD);
    MaterializedTypedefs.push_back(NewTATD->getTemplatedDecl());

    return Base::RebuildTemplateSpecializationType(
        Keyword, TemplateName(NewTATD), TemplateNameLoc, TemplateArgs);
  }

  QualType TransformTypedefType(TypeLocBuilder &TLB, TypedefTypeLoc TL) {
    ASTContext &Context = SemaRef.getASTContext();
    TypedefNameDecl *OrigDecl = TL.getDecl();
    TypedefNameDecl *Decl = OrigDecl;
    const TypedefType *T = TL.getTypePtr();
    // Transform the underlying type of the typedef and clone the Decl only if
    // the typedef has a dependent context.
    bool InDependentContext = OrigDecl->getDeclContext()->isDependentContext();

    // A typedef/alias Decl within the NestedPattern may reference the outer
    // template parameters. They're substituted with corresponding instantiation
    // arguments here and in RebuildTemplateSpecializationType() above.
    // Otherwise, we would have a CTAD guide with "dangling" template
    // parameters.
    // For example,
    //   template <class T> struct Outer {
    //     using Alias = S<T>;
    //     template <class U> struct Inner {
    //       Inner(Alias);
    //     };
    //   };
    if (OuterInstantiationArgs && InDependentContext &&
        T->isInstantiationDependentType()) {
      Decl = cast_if_present<TypedefNameDecl>(
          TypedefNameInstantiator->InstantiateTypedefNameDecl(
              OrigDecl, /*IsTypeAlias=*/isa<TypeAliasDecl>(OrigDecl)));
      if (!Decl)
        return QualType();
      MaterializedTypedefs.push_back(Decl);
    } else if (InDependentContext) {
      TypeLocBuilder InnerTLB;
      QualType Transformed =
          TransformType(InnerTLB, OrigDecl->getTypeSourceInfo()->getTypeLoc());
      TypeSourceInfo *TSI = InnerTLB.getTypeSourceInfo(Context, Transformed);
      if (isa<TypeAliasDecl>(OrigDecl))
        Decl = TypeAliasDecl::Create(
            Context, Context.getTranslationUnitDecl(), OrigDecl->getBeginLoc(),
            OrigDecl->getLocation(), OrigDecl->getIdentifier(), TSI);
      else {
        assert(isa<TypedefDecl>(OrigDecl) && "Not a Type alias or typedef");
        Decl = TypedefDecl::Create(
            Context, Context.getTranslationUnitDecl(), OrigDecl->getBeginLoc(),
            OrigDecl->getLocation(), OrigDecl->getIdentifier(), TSI);
      }
      MaterializedTypedefs.push_back(Decl);
    }

    NestedNameSpecifierLoc QualifierLoc = TL.getQualifierLoc();
    if (QualifierLoc) {
      QualifierLoc = getDerived().TransformNestedNameSpecifierLoc(QualifierLoc);
      if (!QualifierLoc)
        return QualType();
    }

    QualType TDTy = Context.getTypedefType(
        T->getKeyword(), QualifierLoc.getNestedNameSpecifier(), Decl);
    TLB.push<TypedefTypeLoc>(TDTy).set(TL.getElaboratedKeywordLoc(),
                                       QualifierLoc, TL.getNameLoc());
    return TDTy;
  }
};

// Build a deduction guide using the provided information.
//
// A deduction guide can be either a template or a non-template function
// declaration. If \p TemplateParams is null, a non-template function
// declaration will be created.
CXXDeductionGuideDecl *
buildDeductionGuide(Sema &SemaRef, TemplateDecl *OriginalTemplate,
                    TemplateParameterList *TemplateParams,
                    CXXConstructorDecl *Ctor, ExplicitSpecifier ES,
                    TypeSourceInfo *TInfo, SourceLocation LocStart,
                    SourceLocation Loc, SourceLocation LocEnd, bool IsImplicit,
                    llvm::ArrayRef<TypedefNameDecl *> MaterializedTypedefs = {},
                    const AssociatedConstraint &FunctionTrailingRC = {}) {
  DeclContext *DC = OriginalTemplate->getDeclContext();
  auto DeductionGuideName =
      SemaRef.Context.DeclarationNames.getCXXDeductionGuideName(
          OriginalTemplate);

  DeclarationNameInfo Name(DeductionGuideName, Loc);
  ArrayRef<ParmVarDecl *> Params =
      TInfo->getTypeLoc().castAs<FunctionProtoTypeLoc>().getParams();

  // Build the implicit deduction guide template.
  QualType GuideType = TInfo->getType();

  // In CUDA/HIP mode, avoid duplicate implicit guides that differ only in CUDA
  // target attributes (same constructor signature and constraints).
  if (IsImplicit && Ctor && SemaRef.getLangOpts().CUDA) {
    SmallVector<AssociatedConstraint, 4> NewACs;
    Ctor->getAssociatedConstraints(NewACs);

    for (NamedDecl *Existing : DC->lookup(DeductionGuideName)) {
      auto *ExistingFT = dyn_cast<FunctionTemplateDecl>(Existing);
      auto *ExistingGuide =
          ExistingFT
              ? dyn_cast<CXXDeductionGuideDecl>(ExistingFT->getTemplatedDecl())
              : dyn_cast<CXXDeductionGuideDecl>(Existing);
      if (!ExistingGuide)
        continue;

      // Only consider guides that were also synthesized from a constructor.
      auto *ExistingCtor = ExistingGuide->getCorrespondingConstructor();
      if (!ExistingCtor)
        continue;

      // If the underlying constructors are overloads (different signatures once
      // CUDA attributes are ignored), they should each get their own guides.
      if (SemaRef.IsOverload(Ctor, ExistingCtor,
                             /*UseMemberUsingDeclRules=*/false,
                             /*ConsiderCudaAttrs=*/false))
        continue;

      // At this point, the constructors have the same signature ignoring CUDA
      // attributes. Decide whether their associated constraints are also the
      // same; only in that case do we treat one guide as a duplicate of the
      // other.
      SmallVector<AssociatedConstraint, 4> ExistingACs;
      ExistingCtor->getAssociatedConstraints(ExistingACs);

      if (HaveSameAssociatedConstraints(SemaRef, ExistingCtor, ExistingACs,
                                        Ctor, NewACs))
        return ExistingGuide;
    }
  }

  auto *Guide = CXXDeductionGuideDecl::Create(
      SemaRef.Context, DC, LocStart, ES, Name, GuideType, TInfo, LocEnd, Ctor,
      DeductionCandidate::Normal, FunctionTrailingRC);
  Guide->setImplicit(IsImplicit);
  Guide->setParams(Params);

  for (auto *Param : Params)
    Param->setDeclContext(Guide);
  for (auto *TD : MaterializedTypedefs)
    TD->setDeclContext(Guide);
  if (isa<CXXRecordDecl>(DC))
    Guide->setAccess(AS_public);

  if (!TemplateParams) {
    DC->addDecl(Guide);
    return Guide;
  }

  auto *GuideTemplate = FunctionTemplateDecl::Create(
      SemaRef.Context, DC, Loc, DeductionGuideName, TemplateParams, Guide);
  GuideTemplate->setImplicit(IsImplicit);
  Guide->setDescribedFunctionTemplate(GuideTemplate);

  if (isa<CXXRecordDecl>(DC))
    GuideTemplate->setAccess(AS_public);

  DC->addDecl(GuideTemplate);
  return Guide;
}

// Transform a given template type parameter `TTP`.
TemplateTypeParmDecl *
transformTemplateParam(Sema &SemaRef, DeclContext *DC,
                       TemplateTypeParmDecl *TTP,
                       MultiLevelTemplateArgumentList &Args, unsigned NewDepth,
                       unsigned NewIndex, bool EvaluateConstraint) {
  // TemplateTypeParmDecl's index cannot be changed after creation, so
  // substitute it directly.
  auto *NewTTP = TemplateTypeParmDecl::Create(
      SemaRef.Context, DC, TTP->getBeginLoc(), TTP->getLocation(), NewDepth,
      NewIndex, TTP->getIdentifier(), TTP->wasDeclaredWithTypename(),
      TTP->isParameterPack(), TTP->hasTypeConstraint(),
      TTP->getNumExpansionParameters());
  if (const auto *TC = TTP->getTypeConstraint())
    SemaRef.SubstTypeConstraint(NewTTP, TC, Args,
                                /*EvaluateConstraint=*/EvaluateConstraint);
  if (TTP->hasDefaultArgument()) {
    TemplateArgumentLoc InstantiatedDefaultArg;
    if (!SemaRef.SubstTemplateArgument(
            TTP->getDefaultArgument(), Args, InstantiatedDefaultArg,
            TTP->getDefaultArgumentLoc(), TTP->getDeclName()))
      NewTTP->setDefaultArgument(SemaRef.Context, InstantiatedDefaultArg);
  }
  SemaRef.CurrentInstantiationScope->InstantiatedLocal(TTP, NewTTP);
  return NewTTP;
}

NonTypeTemplateParmDecl *
transformTemplateParam(Sema &SemaRef, DeclContext *DC,
                       NonTypeTemplateParmDecl *TTP, unsigned NewDepth,
                       unsigned NewIndex,
                       MultiLevelTemplateArgumentList &Args) {
  NonTypeTemplateParmDecl *NewTTP;
  if (TTP->isExpandedParameterPack()) {
    SmallVector<TypeSourceInfo *, 4> ExpandedTypeSourceInfos(
        TTP->getNumExpansionTypes());
    SmallVector<QualType, 4> ExpandedTypes(TTP->getNumExpansionTypes());
    for (unsigned I = 0, N = TTP->getNumExpansionTypes(); I != N; ++I) {
      TypeSourceInfo *NewTSI =
          SemaRef.SubstType(TTP->getExpansionTypeSourceInfo(I), Args,
                            TTP->getLocation(), TTP->getDeclName());
      assert(NewTSI);

      QualType NewT =
          SemaRef.CheckNonTypeTemplateParameterType(NewTSI, TTP->getLocation());
      assert(!NewT.isNull());

      ExpandedTypeSourceInfos[I] = NewTSI;
      ExpandedTypes[I] = NewT;
    }
    NewTTP = NonTypeTemplateParmDecl::Create(
        SemaRef.Context, DC, TTP->getBeginLoc(), TTP->getLocation(), NewDepth,
        NewIndex, TTP->getIdentifier(), TTP->getType(),
        TTP->getTypeSourceInfo(), ExpandedTypes, ExpandedTypeSourceInfos);
  } else {
    TypeSourceInfo *NewTSI = SemaRef.SubstType(
        TTP->getTypeSourceInfo(), Args, TTP->getLocation(), TTP->getDeclName());
    assert(NewTSI);

    QualType NewT =
        SemaRef.CheckNonTypeTemplateParameterType(NewTSI, TTP->getLocation());
    assert(!NewT.isNull());

    NewTTP = NonTypeTemplateParmDecl::Create(
        SemaRef.Context, DC, TTP->getBeginLoc(), TTP->getLocation(), NewDepth,
        NewIndex, TTP->getIdentifier(), NewT, TTP->isParameterPack(), NewTSI);
  }

  if (TypeSourceInfo *TSI = TTP->getTypeSourceInfo();
      AutoTypeLoc AutoLoc = TSI->getTypeLoc().getContainedAutoTypeLoc()) {
    if (AutoLoc.isConstrained()) {
      SourceLocation EllipsisLoc;
      if (TTP->isExpandedParameterPack())
        EllipsisLoc =
            TSI->getTypeLoc().getAs<PackExpansionTypeLoc>().getEllipsisLoc();
      else if (auto *Constraint = dyn_cast_if_present<CXXFoldExpr>(
                   TTP->getPlaceholderTypeConstraint()))
        EllipsisLoc = Constraint->getEllipsisLoc();
      // Note: We attach the non-instantiated constraint here, so that it can be
      // instantiated relative to the top level, like all our other
      // constraints.
      if (SemaRef.AttachTypeConstraint(AutoLoc, /*NewConstrainedParm=*/NewTTP,
                                       /*OrigConstrainedParm=*/TTP,
                                       EllipsisLoc))
        llvm_unreachable("unexpected failure attaching type constraint");
    }
  }

  NewTTP->setAccess(AS_public);
  NewTTP->setImplicit(TTP->isImplicit());

  if (TTP->hasDefaultArgument()) {
    TemplateArgumentLoc InstantiatedDefaultArg;
    if (!SemaRef.SubstTemplateArgument(
            TTP->getDefaultArgument(), Args, InstantiatedDefaultArg,
            TTP->getDefaultArgumentLoc(), TTP->getDeclName()))
      NewTTP->setDefaultArgument(SemaRef.Context, InstantiatedDefaultArg);
  }

  SemaRef.CurrentInstantiationScope->InstantiatedLocal(TTP, NewTTP);
  return NewTTP;
}

TemplateParameterList *
transformTemplateParameters(Sema &SemaRef, DeclContext *DC,
                            TemplateParameterList *TPL,
                            MultiLevelTemplateArgumentList &Args,
                            unsigned NewDepth, bool EvaluateConstraint);

TemplateTemplateParmDecl *
transformTemplateParam(Sema &SemaRef, DeclContext *DC,
                       TemplateTemplateParmDecl *TTP, unsigned NewDepth,
                       unsigned NewIndex, MultiLevelTemplateArgumentList &Args,
                       bool EvaluateConstraint) {
  TemplateTemplateParmDecl *NewTTP;
  if (TTP->isExpandedParameterPack()) {
    SmallVector<TemplateParameterList *, 4> ExpandedTPLs(
        TTP->getNumExpansionTemplateParameters());
    for (unsigned I = 0, N = TTP->getNumExpansionTemplateParameters(); I != N;
         ++I)
      ExpandedTPLs[I] = transformTemplateParameters(
          SemaRef, DC, TTP->getExpansionTemplateParameters(I), Args,
          NewDepth + 1, EvaluateConstraint);
    NewTTP = TemplateTemplateParmDecl::Create(
        SemaRef.Context, DC, TTP->getLocation(), NewDepth, NewIndex,
        TTP->getIdentifier(), TTP->templateParameterKind(),
        TTP->wasDeclaredWithTypename(), TTP->getTemplateParameters(),
        ExpandedTPLs);
  } else {
    TemplateParameterList *NewTPL =
        transformTemplateParameters(SemaRef, DC, TTP->getTemplateParameters(),
                                    Args, NewDepth + 1, EvaluateConstraint);
    NewTTP = TemplateTemplateParmDecl::Create(
        SemaRef.Context, DC, TTP->getLocation(), NewDepth, NewIndex,
        TTP->isParameterPack(), TTP->getIdentifier(),
        TTP->templateParameterKind(), TTP->wasDeclaredWithTypename(), NewTPL);
  }

  NewTTP->setAccess(AS_public);
  NewTTP->setImplicit(TTP->isImplicit());

  if (TTP->hasDefaultArgument()) {
    TemplateArgumentLoc InstantiatedDefaultArg;
    if (!SemaRef.SubstTemplateArgument(
            TTP->getDefaultArgument(), Args, InstantiatedDefaultArg,
            TTP->getDefaultArgumentLoc(), TTP->getDeclName()))
      NewTTP->setDefaultArgument(SemaRef.Context, InstantiatedDefaultArg);
  }

  SemaRef.CurrentInstantiationScope->InstantiatedLocal(TTP, NewTTP);
  return NewTTP;
}

NamedDecl *transformTemplateParameter(Sema &SemaRef, DeclContext *DC,
                                      NamedDecl *TemplateParam,
                                      MultiLevelTemplateArgumentList &Args,
                                      unsigned NewIndex, unsigned NewDepth,
                                      bool EvaluateConstraint = true) {
  if (auto *TTP = dyn_cast<TemplateTypeParmDecl>(TemplateParam))
    return transformTemplateParam(SemaRef, DC, TTP, Args, NewDepth, NewIndex,
                                  EvaluateConstraint);
  if (auto *NTTP = dyn_cast<NonTypeTemplateParmDecl>(TemplateParam))
    return transformTemplateParam(SemaRef, DC, NTTP, NewDepth, NewIndex, Args);
  if (auto *TTP = dyn_cast<TemplateTemplateParmDecl>(TemplateParam))
    return transformTemplateParam(SemaRef, DC, TTP, NewDepth, NewIndex, Args,
                                  EvaluateConstraint);
  llvm_unreachable("Unhandled template parameter types");
}

TemplateParameterList *
transformTemplateParameters(Sema &SemaRef, DeclContext *DC,
                            TemplateParameterList *TPL,
                            MultiLevelTemplateArgumentList &Args,
                            unsigned NewDepth, bool EvaluateConstraint) {
  SmallVector<NamedDecl *, 4> Params(TPL->size());
  for (unsigned I = 0, E = TPL->size(); I < E; ++I) {
    Params[I] = transformTemplateParameter(SemaRef, DC, TPL->getParam(I), Args,
                                           /*NewIndex=*/I, NewDepth,
                                           EvaluateConstraint);
  }
  return TemplateParameterList::Create(
      SemaRef.Context, TPL->getTemplateLoc(), TPL->getLAngleLoc(), Params,
      TPL->getRAngleLoc(), TPL->getRequiresClause());
}

/// Transform to convert portions of a constructor declaration into the
/// corresponding deduction guide, per C++1z [over.match.class.deduct]p1.
struct ConvertConstructorToDeductionGuideTransform {
  ConvertConstructorToDeductionGuideTransform(Sema &S,
                                              ClassTemplateDecl *Template)
      : SemaRef(S), Template(Template) {
    // If the template is nested, then we need to use the original
    // pattern to iterate over the constructors.
    ClassTemplateDecl *Pattern = Template;
    while (Pattern->getInstantiatedFromMemberTemplate()) {
      if (Pattern->isMemberSpecialization())
        break;
      Pattern = Pattern->getInstantiatedFromMemberTemplate();
      NestedPattern = Pattern;
    }

    if (NestedPattern)
      OuterInstantiationArgs = SemaRef.getTemplateInstantiationArgs(Template);
  }

  Sema &SemaRef;
  ClassTemplateDecl *Template;
  ClassTemplateDecl *NestedPattern = nullptr;

  DeclContext *DC = Template->getDeclContext();
  CXXRecordDecl *Primary = Template->getTemplatedDecl();
  DeclarationName DeductionGuideName =
      SemaRef.Context.DeclarationNames.getCXXDeductionGuideName(Template);

  QualType DeducedType = SemaRef.Context.getCanonicalTagType(Primary);

  // Index adjustment to apply to convert depth-1 template parameters into
  // depth-0 template parameters.
  unsigned Depth1IndexAdjustment = Template->getTemplateParameters()->size();

  // Instantiation arguments for the outermost depth-1 templates
  // when the template is nested
  MultiLevelTemplateArgumentList OuterInstantiationArgs;

  /// Transform a constructor declaration into a deduction guide.
  CXXDeductionGuideDecl *transformConstructor(
      FunctionTemplateDecl *FTD, CXXConstructorDecl *CD,
      ArrayRef<AssociatedConstraint> BaseConstraints = {},
      ArrayRef<TemplateArgument> BaseArgs = {},
      CXXDeductionGuideDecl *Source = nullptr,
      ArrayRef<TemplateArgument> EnclosingArgs = {},
      SourceLocation InheritedLoc = {},
      ArrayRef<CXXDeductionGuideDecl *> PrimaryGuides = {}) {
    // A guide inherited through an intermediate base has already substituted
    // that base's arguments and constraints. Keep its original constructor,
    // but start the next substitution from the intermediate signature.
    FunctionDecl *Signature = Source ? cast<FunctionDecl>(Source) : CD;
    // A source guide has a single template parameter list [class, ctor].
    // A constructor template still has two distinct levels. In the former
    // case substitute the class prefix, then rebind each remaining parameter
    // in order so that defaults and constraints can refer to earlier ones.
    const unsigned ClassPrefix = Source && FTD ? BaseArgs.size() : 0;
    // BaseArgs already refer to the instantiated derived template. Applying
    // its enclosing arguments again would bind Base<T> to Outer<T>'s T.
    llvm::SaveAndRestore<ClassTemplateDecl *> SavePattern(NestedPattern);
    if (!BaseArgs.empty())
      NestedPattern = nullptr;
    auto AddClassLevel = [&](MultiLevelTemplateArgumentList &Args) {
      if (ClassPrefix)
        return;
      if (!BaseArgs.empty()) {
        Args.addOuterTemplateArguments(BaseArgs);
        if (!EnclosingArgs.empty())
          Args.addOuterTemplateArguments(EnclosingArgs);
      } else {
        Args.addOuterRetainedLevel();
        if (NestedPattern)
          Args.addOuterRetainedLevels(NestedPattern->getTemplateDepth());
      }
    };
    SmallVector<TemplateArgument, 16> SubstArgs;

    LocalInstantiationScope Scope(SemaRef);

    // C++ [over.match.class.deduct]p1:
    // -- For each constructor of the class template designated by the
    //    template-name, a function template with the following properties:

    //    -- The template parameters are the template parameters of the class
    //       template followed by the template parameters (including default
    //       template arguments) of the constructor, if any.
    TemplateParameterList *TemplateParams =
        SemaRef.GetTemplateParameterList(Template);
    SmallVector<TemplateArgument, 16> Depth1Args;
    AssociatedConstraint OuterRC(TemplateParams->getRequiresClause());
    if (FTD) {
      TemplateParameterList *InnerParams = FTD->getTemplateParameters();
      SmallVector<NamedDecl *, 16> AllParams;
      AllParams.reserve(TemplateParams->size() + InnerParams->size());
      AllParams.insert(AllParams.begin(), TemplateParams->begin(),
                       TemplateParams->end());
      SubstArgs.reserve(InnerParams->size());
      Depth1Args.reserve(InnerParams->size());
      if (ClassPrefix) {
        SubstArgs.append(BaseArgs.begin(), BaseArgs.end());
        Depth1Args.append(BaseArgs.begin(), BaseArgs.end());
      }

      // Later template parameters could refer to earlier ones, so build up
      // a list of substituted template arguments as we go.
      for (NamedDecl *Param : llvm::drop_begin(*InnerParams, ClassPrefix)) {
        MultiLevelTemplateArgumentList Args;
        Args.setKind(TemplateSubstitutionKind::Rewrite);
        Args.addOuterTemplateArguments(Depth1Args);
        AddClassLevel(Args);
        auto [Depth, Index] = getDepthAndIndex(Param);
        // Depth can be 0 if FTD belongs to a non-template class/a class
        // template specialization with an empty template parameter list. In
        // that case, we don't want the NewDepth to overflow, and it should
        // remain 0.
        NamedDecl *NewParam = transformTemplateParameter(
            SemaRef, DC, Param, Args, Index - ClassPrefix + Depth1IndexAdjustment,
            Depth && EnclosingArgs.empty() ? Depth - 1 : 0);
        if (!NewParam)
          return nullptr;
        // Constraints require that we substitute depth-1 arguments
        // to match depths when substituted for evaluation later
        Depth1Args.push_back(SemaRef.Context.getInjectedTemplateArg(NewParam));

        if (NestedPattern) {
          auto [Depth, Index] = getDepthAndIndex(NewParam);
          NewParam = transformTemplateParameter(
              SemaRef, DC, NewParam, OuterInstantiationArgs, Index,
              Depth - OuterInstantiationArgs.getNumSubstitutedLevels(),
              /*EvaluateConstraint=*/false);
        }

        assert(getDepthAndIndex(NewParam).first == 0 &&
               "Unexpected template parameter depth");

        AllParams.push_back(NewParam);
        SubstArgs.push_back(SemaRef.Context.getInjectedTemplateArg(NewParam));
      }

      // Substitute new template parameters into requires-clause if present.
      Expr *RequiresClause = nullptr;
      if (Expr *InnerRC = InnerParams->getRequiresClause()) {
        MultiLevelTemplateArgumentList Args;
        Args.setKind(TemplateSubstitutionKind::Rewrite);
        Args.addOuterTemplateArguments(Depth1Args);
        AddClassLevel(Args);
        ExprResult E =
            SemaRef.SubstConstraintExprWithoutSatisfaction(InnerRC, Args);
        if (!E.isUsable())
          return nullptr;
        RequiresClause = E.get();
      }

      TemplateParams = TemplateParameterList::Create(
          SemaRef.Context, InnerParams->getTemplateLoc(),
          InnerParams->getLAngleLoc(), AllParams, InnerParams->getRAngleLoc(),
          RequiresClause);
    }

    // If we built a new template-parameter-list, track that we need to
    // substitute references to the old parameters into references to the
    // new ones.
    MultiLevelTemplateArgumentList Args;
    Args.setKind(TemplateSubstitutionKind::Rewrite);
    if (FTD)
      Args.addOuterTemplateArguments(SubstArgs);
    if (!BaseArgs.empty())
      AddClassLevel(Args);
    else if (FTD)
      Args.addOuterRetainedLevel();

    FunctionProtoTypeLoc FPTL = Signature->getTypeSourceInfo()
                                    ->getTypeLoc()
                                    .getAsAdjusted<FunctionProtoTypeLoc>();
    assert(FPTL && "no prototype for constructor declaration");

    // Transform the type of the function, adjusting the return type and
    // replacing references to the old parameters with references to the
    // new ones.
    TypeLocBuilder TLB;
    SmallVector<ParmVarDecl *, 8> Params;
    SmallVector<TypedefNameDecl *, 4> MaterializedTypedefs;
    bool ExpandClassPack = !BaseArgs.empty() &&
                           BaseArgs.back().getKind() == TemplateArgument::Pack;
    QualType NewType = transformFunctionProtoType(
        TLB, FPTL, Params, Args, MaterializedTypedefs, ExpandClassPack);
    if (NewType.isNull())
      return nullptr;
    TypeSourceInfo *NewTInfo = TLB.getTypeSourceInfo(SemaRef.Context, NewType);

    // At this point, the function parameters are already 'instantiated' in the
    // current scope. Substitute into the constructor's trailing
    // requires-clause, if any.
    AssociatedConstraint FunctionTrailingRC;
    if (const AssociatedConstraint &RC = Signature->getTrailingRequiresClause()) {
      MultiLevelTemplateArgumentList ConstraintArgs;
      ConstraintArgs.setKind(TemplateSubstitutionKind::Rewrite);
      if (FTD || BaseArgs.empty())
        ConstraintArgs.addOuterTemplateArguments(Depth1Args);
      AddClassLevel(ConstraintArgs);
      ExprResult E = SemaRef.SubstConstraintExprWithoutSatisfaction(
          const_cast<Expr *>(RC.ConstraintExpr), ConstraintArgs);
      if (!E.isUsable())
        return nullptr;
      FunctionTrailingRC = AssociatedConstraint(E.get(), RC.ArgPackSubstIndex);
    }

    // Inherited constructors from a constrained base template (or a
    // constrained partial specialization of it) carry constraints expressed
    // in the base template parameters. Remap those to the derived guide
    // parameters and conjoin them with the constructor constraint. Without
    // this the guide would be usable when the base specialization is not.
    for (const AssociatedConstraint &BaseRC : BaseConstraints) {
      MultiLevelTemplateArgumentList ClassArgs;
      ClassArgs.setKind(TemplateSubstitutionKind::Rewrite);
      ClassArgs.addOuterTemplateArguments(BaseArgs);
      if (!EnclosingArgs.empty())
        ClassArgs.addOuterTemplateArguments(EnclosingArgs);
      ExprResult E = SemaRef.SubstConstraintExprWithoutSatisfaction(
          const_cast<Expr *>(BaseRC.ConstraintExpr), ClassArgs);
      if (!E.isUsable())
        return nullptr;
      AssociatedConstraint TransformedRC(E.get(), BaseRC.ArgPackSubstIndex);
      if (!FunctionTrailingRC)
        FunctionTrailingRC = TransformedRC;
      else
        FunctionTrailingRC = AssociatedConstraint(
            BinaryOperator::Create(
                SemaRef.Context,
                /*lhs=*/const_cast<Expr *>(TransformedRC.ConstraintExpr),
                /*rhs=*/const_cast<Expr *>(FunctionTrailingRC.ConstraintExpr),
                BO_LAnd, SemaRef.Context.BoolTy, VK_PRValue, OK_Ordinary,
                TemplateParams->getTemplateLoc(), FPOptionsOverride()),
            FunctionTrailingRC.ArgPackSubstIndex);
    }

    // C++ [over.match.class.deduct]p1:
    // If C is defined, for each constructor of C, a function template with
    // the following properties:
    // [...]
    // - The associated constraints are the conjunction of the associated
    // constraints of C and the associated constraints of the constructor, if
    // any.
    if (OuterRC) {
      // The outer template parameters are not transformed, so their
      // associated constraints don't need substitution.
      // FIXME: Should simply add another field for the OuterRC, instead of
      // combining them like this.
      if (!FunctionTrailingRC)
        FunctionTrailingRC = OuterRC;
      else
        FunctionTrailingRC = AssociatedConstraint(
            BinaryOperator::Create(
                SemaRef.Context,
                /*lhs=*/const_cast<Expr *>(OuterRC.ConstraintExpr),
                /*rhs=*/const_cast<Expr *>(FunctionTrailingRC.ConstraintExpr),
                BO_LAnd, SemaRef.Context.BoolTy, VK_PRValue, OK_Ordinary,
                TemplateParams->getTemplateLoc(), FPOptionsOverride()),
            FunctionTrailingRC.ArgPackSubstIndex);
    }

    // Partial specializations may supply additional constructor signatures.
    // Do not add a second candidate for an already viable primary signature.
    for (auto *G : PrimaryGuides)
      if (!G->getTrailingRequiresClause() &&
          G->getDescribedFunctionTemplate()->getTemplateParameters() ==
              TemplateParams &&
          SemaRef.Context.hasSameType(G->getType(), NewType))
        return nullptr;

    ExplicitSpecifier ES =
        Source ? Source->getExplicitSpecifier() : CD->getExplicitSpecifier();
    // Rewrite explicit(bool) in the same parameter space as the signature.
    // It may still depend on the eventual deduction of the derived arguments.
    if (!BaseArgs.empty() && ES.getExpr()) {
      ES = SemaRef.instantiateExplicitSpecifier(Args, ES);
      if (ES.isInvalid())
        return nullptr;
    }
    return buildDeductionGuide(
        SemaRef, Template, TemplateParams, CD, ES,
        NewTInfo, InheritedLoc.isValid() ? InheritedLoc : CD->getBeginLoc(),
        InheritedLoc.isValid() ? InheritedLoc : CD->getLocation(),
        InheritedLoc.isValid() ? InheritedLoc : CD->getEndLoc(),
        /*IsImplicit=*/true, MaterializedTypedefs, FunctionTrailingRC);
  }

  /// Build a deduction guide with the specified parameter types.
  CXXDeductionGuideDecl *
  buildSimpleDeductionGuide(MutableArrayRef<QualType> ParamTypes,
                            SourceLocation Loc = {}) {
    if (Loc.isInvalid())
      Loc = Template->getLocation();

    // Build the requested type.
    FunctionProtoType::ExtProtoInfo EPI;
    EPI.HasTrailingReturn = true;
    QualType Result = SemaRef.BuildFunctionType(DeducedType, ParamTypes, Loc,
                                                DeductionGuideName, EPI);
    TypeSourceInfo *TSI = SemaRef.Context.getTrivialTypeSourceInfo(Result, Loc);
    if (NestedPattern)
      TSI = SemaRef.SubstType(TSI, OuterInstantiationArgs, Loc,
                              DeductionGuideName);

    if (!TSI)
      return nullptr;

    FunctionProtoTypeLoc FPTL =
        TSI->getTypeLoc().castAs<FunctionProtoTypeLoc>();

    // Build the parameters, needed during deduction / substitution.
    SmallVector<ParmVarDecl *, 4> Params;
    for (auto T : ParamTypes) {
      auto *TSI = SemaRef.Context.getTrivialTypeSourceInfo(T, Loc);
      if (NestedPattern)
        TSI = SemaRef.SubstType(TSI, OuterInstantiationArgs, Loc,
                                DeclarationName());
      if (!TSI)
        return nullptr;

      ParmVarDecl *NewParam =
          ParmVarDecl::Create(SemaRef.Context, DC, Loc, Loc, nullptr,
                              TSI->getType(), TSI, SC_None, nullptr);
      NewParam->setScopeInfo(0, Params.size());
      FPTL.setParam(Params.size(), NewParam);
      Params.push_back(NewParam);
    }

    return buildDeductionGuide(
        SemaRef, Template, SemaRef.GetTemplateParameterList(Template), nullptr,
        ExplicitSpecifier(), TSI, Loc, Loc, Loc, /*IsImplicit=*/true);
  }

private:
  QualType transformFunctionProtoType(
      TypeLocBuilder &TLB, FunctionProtoTypeLoc TL,
      SmallVectorImpl<ParmVarDecl *> &Params,
      MultiLevelTemplateArgumentList &Args,
      SmallVectorImpl<TypedefNameDecl *> &MaterializedTypedefs,
      bool ExpandClassPack) {
    SmallVector<QualType, 4> ParamTypes;
    const FunctionProtoType *T = TL.getTypePtr();

    //    -- The types of the function parameters are those of the constructor.
    if (ExpandClassPack) {
      // A base pack may expand to a fixed prefix followed by another pack.
      // Let normal instantiation decide the number and types of parameters.
      Sema::ExtParameterInfoBuilder Infos;
      if (SemaRef.SubstParmTypes(TL.getBeginLoc(), TL.getParams(), nullptr,
                                 Args, ParamTypes, &Params, Infos))
        return QualType();
    } else {
      for (auto *OldParam : TL.getParams()) {
        ParmVarDecl *NewParam = OldParam;
        // Given
        //   template <class T> struct C {
        //     template <class U> struct D {
        //       template <class V> D(U, V);
        //     };
        //   };
        // First, transform all the references to template parameters that are
        // defined outside of the surrounding class template. That is T in the
        // above example.
        if (NestedPattern) {
          NewParam = transformFunctionTypeParam(
              NewParam, OuterInstantiationArgs, MaterializedTypedefs,
              /*TransformingOuterPatterns=*/true);
          if (!NewParam)
            return QualType();
        }
        // Then, transform all the references to template parameters that are
        // defined at the class template and the constructor. In this example,
        // they're U and V, respectively.
        NewParam =
            transformFunctionTypeParam(NewParam, Args, MaterializedTypedefs,
                                       /*TransformingOuterPatterns=*/false);
        if (!NewParam)
          return QualType();
        ParamTypes.push_back(NewParam->getType());
        Params.push_back(NewParam);
      }
    }

    //    -- The return type is the class template specialization designated by
    //       the template-name and template arguments corresponding to the
    //       template parameters obtained from the class template.
    //
    // We use the injected-class-name type of the primary template instead.
    // This has the convenient property that it is different from any type that
    // the user can write in a deduction-guide (because they cannot enter the
    // context of the template), so implicit deduction guides can never collide
    // with explicit ones.
    QualType ReturnType = DeducedType;
    auto TTL = TLB.push<TagTypeLoc>(ReturnType);
    TTL.setElaboratedKeywordLoc(SourceLocation());
    TTL.setQualifierLoc(NestedNameSpecifierLoc());
    TTL.setNameLoc(Primary->getLocation());

    // Resolving a wording defect, we also inherit the variadicness of the
    // constructor.
    FunctionProtoType::ExtProtoInfo EPI;
    EPI.Variadic = T->isVariadic();
    EPI.HasTrailingReturn = true;

    QualType Result = SemaRef.BuildFunctionType(
        ReturnType, ParamTypes, TL.getBeginLoc(), DeductionGuideName, EPI);
    if (Result.isNull())
      return QualType();

    FunctionProtoTypeLoc NewTL = TLB.push<FunctionProtoTypeLoc>(Result);
    NewTL.setLocalRangeBegin(TL.getLocalRangeBegin());
    NewTL.setLParenLoc(TL.getLParenLoc());
    NewTL.setRParenLoc(TL.getRParenLoc());
    NewTL.setExceptionSpecRange(SourceRange());
    NewTL.setLocalRangeEnd(TL.getLocalRangeEnd());
    for (unsigned I = 0, E = NewTL.getNumParams(); I != E; ++I)
      NewTL.setParam(I, Params[I]);

    return Result;
  }

  ParmVarDecl *transformFunctionTypeParam(
      ParmVarDecl *OldParam, MultiLevelTemplateArgumentList &Args,
      llvm::SmallVectorImpl<TypedefNameDecl *> &MaterializedTypedefs,
      bool TransformingOuterPatterns) {
    TypeSourceInfo *OldTSI = OldParam->getTypeSourceInfo();
    TypeSourceInfo *NewTSI;
    if (auto PackTL = OldTSI->getTypeLoc().getAs<PackExpansionTypeLoc>()) {
      // Expand out the one and only element in each inner pack.
      Sema::ArgPackSubstIndexRAII SubstIndex(SemaRef, 0u);
      NewTSI =
          SemaRef.SubstType(PackTL.getPatternLoc(), Args,
                            OldParam->getLocation(), OldParam->getDeclName());
      if (!NewTSI)
        return nullptr;
      NewTSI =
          SemaRef.CheckPackExpansion(NewTSI, PackTL.getEllipsisLoc(),
                                     PackTL.getTypePtr()->getNumExpansions());
    } else
      NewTSI = SemaRef.SubstType(OldTSI, Args, OldParam->getLocation(),
                                 OldParam->getDeclName());
    if (!NewTSI)
      return nullptr;

    // Extract the type. This (for instance) replaces references to typedef
    // members of the current instantiations with the definitions of those
    // typedefs, avoiding triggering instantiation of the deduced type during
    // deduction.
    NewTSI = ExtractTypeForDeductionGuide(
                 SemaRef, MaterializedTypedefs, NestedPattern,
                 TransformingOuterPatterns ? &Args : nullptr)
                 .transform(NewTSI);
    if (!NewTSI)
      return nullptr;
    // Resolving a wording defect, we also inherit default arguments from the
    // constructor.
    ExprResult NewDefArg;
    if (OldParam->hasDefaultArg()) {
      // We don't care what the value is (we won't use it); just create a
      // placeholder to indicate there is a default argument.
      QualType ParamTy = NewTSI->getType();
      NewDefArg = new (SemaRef.Context)
          OpaqueValueExpr(OldParam->getDefaultArgRange().getBegin(),
                          ParamTy.getNonLValueExprType(SemaRef.Context),
                          ParamTy->isLValueReferenceType()   ? VK_LValue
                          : ParamTy->isRValueReferenceType() ? VK_XValue
                                                             : VK_PRValue);
    }
    // Handle arrays and functions decay.
    auto NewType = NewTSI->getType();
    if (NewType->isArrayType() || NewType->isFunctionType())
      NewType = SemaRef.Context.getDecayedType(NewType);

    ParmVarDecl *NewParam = ParmVarDecl::Create(
        SemaRef.Context, DC, OldParam->getInnerLocStart(),
        OldParam->getLocation(), OldParam->getIdentifier(), NewType, NewTSI,
        OldParam->getStorageClass(), NewDefArg.get());
    NewParam->setScopeInfo(OldParam->getFunctionScopeDepth(),
                           OldParam->getFunctionScopeIndex());
    SemaRef.CurrentInstantiationScope->InstantiatedLocal(OldParam, NewParam);
    return NewParam;
  }
};

// Find all template parameters that appear in the given DeducedArgs.
// Return the indices of the template parameters in the TemplateParams.
SmallVector<unsigned> TemplateParamsReferencedInTemplateArgumentList(
    Sema &SemaRef, const TemplateParameterList *TemplateParamsList,
    ArrayRef<TemplateArgument> DeducedArgs) {

  llvm::SmallBitVector ReferencedTemplateParams(TemplateParamsList->size());
  SemaRef.MarkUsedTemplateParameters(
      DeducedArgs, TemplateParamsList->getDepth(), ReferencedTemplateParams);

  auto MarkDefaultArgs = [&](auto *Param) {
    if (!Param->hasDefaultArgument())
      return;
    SemaRef.MarkUsedTemplateParameters(
        Param->getDefaultArgument().getArgument(),
        TemplateParamsList->getDepth(), ReferencedTemplateParams);
  };

  for (unsigned Index = 0; Index < TemplateParamsList->size(); ++Index) {
    if (!ReferencedTemplateParams[Index])
      continue;
    auto *Param = TemplateParamsList->getParam(Index);
    if (auto *TTPD = dyn_cast<TemplateTypeParmDecl>(Param))
      MarkDefaultArgs(TTPD);
    else if (auto *NTTPD = dyn_cast<NonTypeTemplateParmDecl>(Param))
      MarkDefaultArgs(NTTPD);
    else
      MarkDefaultArgs(cast<TemplateTemplateParmDecl>(Param));
  }

  SmallVector<unsigned> Results;
  for (unsigned Index = 0; Index < TemplateParamsList->size(); ++Index) {
    if (ReferencedTemplateParams[Index])
      Results.push_back(Index);
  }
  return Results;
}

bool hasDeclaredDeductionGuides(DeclarationName Name, DeclContext *DC) {
  // Check whether we've already declared deduction guides for this template.
  // FIXME: Consider storing a flag on the template to indicate this.
  assert(Name.getNameKind() ==
             DeclarationName::NameKind::CXXDeductionGuideName &&
         "name must be a deduction guide name");
  auto Existing = DC->lookup(Name);
  for (auto *D : Existing)
    if (D->isImplicit())
      return true;
  return false;
}

// Returns all source deduction guides associated with the declared
// deduction guides that have the specified deduction guide name.
llvm::DenseSet<const NamedDecl *> getSourceDeductionGuides(DeclarationName Name,
                                                           DeclContext *DC) {
  assert(Name.getNameKind() ==
             DeclarationName::NameKind::CXXDeductionGuideName &&
         "name must be a deduction guide name");
  llvm::DenseSet<const NamedDecl *> Result;
  for (auto *D : DC->lookup(Name)) {
    if (const auto *FTD = dyn_cast<FunctionTemplateDecl>(D))
      D = FTD->getTemplatedDecl();

    if (const auto *GD = dyn_cast<CXXDeductionGuideDecl>(D)) {
      assert(GD->getSourceDeductionGuide() &&
             "deduction guide for alias template must have a source deduction "
             "guide");
      Result.insert(GD->getSourceDeductionGuide());
    }
  }
  return Result;
}

// Build the associated constraints for the alias deduction guides.
// C++ [over.match.class.deduct]p3.3:
//   The associated constraints ([temp.constr.decl]) are the conjunction of the
//   associated constraints of g and a constraint that is satisfied if and only
//   if the arguments of A are deducible (see below) from the return type.
//
// The return result is expected to be the require-clause for the synthesized
// alias deduction guide.
Expr *
buildAssociatedConstraints(Sema &SemaRef, FunctionTemplateDecl *F,
                           TypeAliasTemplateDecl *AliasTemplate,
                           ArrayRef<DeducedTemplateArgument> DeduceResults,
                           unsigned FirstUndeducedParamIdx, Expr *IsDeducible) {
  Expr *RC = F->getTemplateParameters()->getRequiresClause();
  if (!RC)
    return IsDeducible;

  ASTContext &Context = SemaRef.Context;
  LocalInstantiationScope Scope(SemaRef);

  // In the clang AST, constraint nodes are deliberately not instantiated unless
  // they are actively being evaluated. Consequently, occurrences of template
  // parameters in the require-clause expression have a subtle "depth"
  // difference compared to normal occurrences in places, such as function
  // parameters. When transforming the require-clause, we must take this
  // distinction into account:
  //
  //   1) In the transformed require-clause, occurrences of template parameters
  //   must use the "uninstantiated" depth;
  //   2) When substituting on the require-clause expr of the underlying
  //   deduction guide, we must use the entire set of template argument lists;
  //
  // It's important to note that we're performing this transformation on an
  // *instantiated* AliasTemplate.

  // For 1), if the alias template is nested within a class template, we
  // calcualte the 'uninstantiated' depth by adding the substitution level back.
  unsigned AdjustDepth = 0;
  if (auto *PrimaryTemplate =
          AliasTemplate->getInstantiatedFromMemberTemplate())
    AdjustDepth = PrimaryTemplate->getTemplateDepth();

  // We rebuild all template parameters with the uninstantiated depth, and
  // build template arguments refer to them.
  SmallVector<TemplateArgument> AdjustedAliasTemplateArgs;

  for (auto *TP : *AliasTemplate->getTemplateParameters()) {
    // Rebuild any internal references to earlier parameters and reindex
    // as we go.
    MultiLevelTemplateArgumentList Args;
    Args.setKind(TemplateSubstitutionKind::Rewrite);
    Args.addOuterTemplateArguments(AdjustedAliasTemplateArgs);
    NamedDecl *NewParam = transformTemplateParameter(
        SemaRef, AliasTemplate->getDeclContext(), TP, Args,
        /*NewIndex=*/AdjustedAliasTemplateArgs.size(),
        getDepthAndIndex(TP).first + AdjustDepth);

    TemplateArgument NewTemplateArgument =
        Context.getInjectedTemplateArg(NewParam);
    AdjustedAliasTemplateArgs.push_back(NewTemplateArgument);
  }
  // Template arguments used to transform the template arguments in
  // DeducedResults.
  SmallVector<TemplateArgument> TemplateArgsForBuildingRC(
      F->getTemplateParameters()->size());
  // Transform the transformed template args
  MultiLevelTemplateArgumentList Args;
  Args.setKind(TemplateSubstitutionKind::Rewrite);
  Args.addOuterTemplateArguments(AdjustedAliasTemplateArgs);

  for (unsigned Index = 0; Index < DeduceResults.size(); ++Index) {
    const auto &D = DeduceResults[Index];
    if (D.isNull()) { // non-deduced template parameters of f
      NamedDecl *TP = F->getTemplateParameters()->getParam(Index);
      MultiLevelTemplateArgumentList Args;
      Args.setKind(TemplateSubstitutionKind::Rewrite);
      Args.addOuterTemplateArguments(TemplateArgsForBuildingRC);
      // Rebuild the template parameter with updated depth and index.
      NamedDecl *NewParam =
          transformTemplateParameter(SemaRef, F->getDeclContext(), TP, Args,
                                     /*NewIndex=*/FirstUndeducedParamIdx,
                                     getDepthAndIndex(TP).first + AdjustDepth);
      FirstUndeducedParamIdx += 1;
      assert(TemplateArgsForBuildingRC[Index].isNull());
      TemplateArgsForBuildingRC[Index] =
          Context.getInjectedTemplateArg(NewParam);
      continue;
    }
    TemplateArgumentLoc Input =
        SemaRef.getTrivialTemplateArgumentLoc(D, QualType(), SourceLocation{});
    TemplateArgumentLoc Output;
    if (!SemaRef.SubstTemplateArgument(Input, Args, Output)) {
      assert(TemplateArgsForBuildingRC[Index].isNull() &&
             "InstantiatedArgs must be null before setting");
      TemplateArgsForBuildingRC[Index] = Output.getArgument();
    }
  }

  // A list of template arguments for transforming the require-clause of F.
  // It must contain the entire set of template argument lists.
  MultiLevelTemplateArgumentList ArgsForBuildingRC;
  ArgsForBuildingRC.setKind(clang::TemplateSubstitutionKind::Rewrite);
  ArgsForBuildingRC.addOuterTemplateArguments(TemplateArgsForBuildingRC);
  // For 2), if the underlying deduction guide F is nested in a class template,
  // we need the entire template argument list, as the constraint AST in the
  // require-clause of F remains completely uninstantiated.
  //
  // For example:
  //   template <typename T> // depth 0
  //   struct Outer {
  //      template <typename U>
  //      struct Foo { Foo(U); };
  //
  //      template <typename U> // depth 1
  //      requires C<U>
  //      Foo(U) -> Foo<int>;
  //   };
  //   template <typename U>
  //   using AFoo = Outer<int>::Foo<U>;
  //
  // In this scenario, the deduction guide for `Foo` inside `Outer<int>`:
  //   - The occurrence of U in the require-expression is [depth:1, index:0]
  //   - The occurrence of U in the function parameter is [depth:0, index:0]
  //   - The template parameter of U is [depth:0, index:0]
  //
  // We add the outer template arguments which is [int] to the multi-level arg
  // list to ensure that the occurrence U in `C<U>` will be replaced with int
  // during the substitution.
  //
  // NOTE: The underlying deduction guide F is instantiated -- either from an
  // explicitly-written deduction guide member, or from a constructor.
  // getInstantiatedFromMemberTemplate() can only handle the former case, so we
  // check the DeclContext kind.
  if (F->getLexicalDeclContext()->getDeclKind() ==
      clang::Decl::ClassTemplateSpecialization) {
    auto OuterLevelArgs = SemaRef.getTemplateInstantiationArgs(
        F, F->getLexicalDeclContext(),
        /*Final=*/false, /*Innermost=*/std::nullopt,
        /*RelativeToPrimary=*/true,
        /*Pattern=*/nullptr,
        /*ForConstraintInstantiation=*/true);
    for (auto It : OuterLevelArgs)
      ArgsForBuildingRC.addOuterTemplateArguments(It.Args);
  }

  ExprResult E = SemaRef.SubstExpr(RC, ArgsForBuildingRC);
  if (E.isInvalid())
    return nullptr;

  auto Conjunction =
      SemaRef.BuildBinOp(SemaRef.getCurScope(), SourceLocation{},
                         BinaryOperatorKind::BO_LAnd, E.get(), IsDeducible);
  if (Conjunction.isInvalid())
    return nullptr;
  return Conjunction.getAs<Expr>();
}
// Build the is_deducible constraint for the alias deduction guides.
// [over.match.class.deduct]p3.3:
//    ... and a constraint that is satisfied if and only if the arguments
//    of A are deducible (see below) from the return type.
Expr *buildIsDeducibleConstraint(Sema &SemaRef,
                                 TypeAliasTemplateDecl *AliasTemplate,
                                 QualType ReturnType,
                                 SmallVector<NamedDecl *> TemplateParams) {
  ASTContext &Context = SemaRef.Context;
  // Constraint AST nodes must use uninstantiated depth.
  if (auto *PrimaryTemplate =
          AliasTemplate->getInstantiatedFromMemberTemplate();
      PrimaryTemplate && TemplateParams.size() > 0) {
    LocalInstantiationScope Scope(SemaRef);

    // Adjust the depth for TemplateParams.
    unsigned AdjustDepth = PrimaryTemplate->getTemplateDepth();
    SmallVector<TemplateArgument> TransformedTemplateArgs;
    for (auto *TP : TemplateParams) {
      // Rebuild any internal references to earlier parameters and reindex
      // as we go.
      MultiLevelTemplateArgumentList Args;
      Args.setKind(TemplateSubstitutionKind::Rewrite);
      Args.addOuterTemplateArguments(TransformedTemplateArgs);
      NamedDecl *NewParam = transformTemplateParameter(
          SemaRef, AliasTemplate->getDeclContext(), TP, Args,
          /*NewIndex=*/TransformedTemplateArgs.size(),
          getDepthAndIndex(TP).first + AdjustDepth);

      TemplateArgument NewTemplateArgument =
          Context.getInjectedTemplateArg(NewParam);
      TransformedTemplateArgs.push_back(NewTemplateArgument);
    }
    // Transformed the ReturnType to restore the uninstantiated depth.
    MultiLevelTemplateArgumentList Args;
    Args.setKind(TemplateSubstitutionKind::Rewrite);
    Args.addOuterTemplateArguments(TransformedTemplateArgs);
    ReturnType = SemaRef.SubstType(
        ReturnType, Args, AliasTemplate->getLocation(),
        Context.DeclarationNames.getCXXDeductionGuideName(AliasTemplate));
  }

  SmallVector<TypeSourceInfo *> IsDeducibleTypeTraitArgs = {
      Context.getTrivialTypeSourceInfo(
          Context.getDeducedTemplateSpecializationType(
              DeducedKind::DeducedAsDependent,
              /*DeducedAsType=*/QualType(), ElaboratedTypeKeyword::None,
              TemplateName(AliasTemplate)),
          AliasTemplate->getLocation()), // template specialization type whose
                                         // arguments will be deduced.
      Context.getTrivialTypeSourceInfo(
          ReturnType, AliasTemplate->getLocation()), // type from which template
                                                     // arguments are deduced.
  };
  return TypeTraitExpr::Create(
      Context, Context.getLogicalOperationType(), AliasTemplate->getLocation(),
      TypeTrait::BTT_IsDeducible, IsDeducibleTypeTraitArgs,
      AliasTemplate->getLocation(), /*Value*/ false);
}

std::pair<TemplateDecl *, llvm::ArrayRef<TemplateArgument>>
getRHSTemplateDeclAndArgs(Sema &SemaRef, TypeAliasTemplateDecl *AliasTemplate) {
  auto RhsType = AliasTemplate->getTemplatedDecl()->getUnderlyingType();
  TemplateDecl *Template = nullptr;
  llvm::ArrayRef<TemplateArgument> AliasRhsTemplateArgs;
  if (const auto *TST = RhsType->getAs<TemplateSpecializationType>()) {
    // Cases where the RHS of the alias is dependent. e.g.
    //   template<typename T>
    //   using AliasFoo1 = Foo<T>; // a class/type alias template specialization
    Template = TST->getTemplateName().getAsTemplateDecl();
    AliasRhsTemplateArgs =
        TST->getAsNonAliasTemplateSpecializationType()->template_arguments();
  } else if (const auto *RT = RhsType->getAs<RecordType>()) {
    // Cases where template arguments in the RHS of the alias are not
    // dependent. e.g.
    //   using AliasFoo = Foo<bool>;
    if (const auto *CTSD =
            dyn_cast<ClassTemplateSpecializationDecl>(RT->getDecl())) {
      Template = CTSD->getSpecializedTemplate();
      AliasRhsTemplateArgs = CTSD->getTemplateArgs().asArray();
    }
  }
  return {Template, AliasRhsTemplateArgs};
}

bool IsNonDeducedArgument(const TemplateArgument &TA) {
  // The following cases indicate the template argument is non-deducible:
  //   1. The result is null. E.g. When it comes from a default template
  //   argument that doesn't appear in the alias declaration.
  //   2. The template parameter is a pack and that cannot be deduced from
  //   the arguments within the alias declaration.
  // Non-deducible template parameters will persist in the transformed
  // deduction guide.
  return TA.isNull() ||
         (TA.getKind() == TemplateArgument::Pack &&
          llvm::any_of(TA.pack_elements(), IsNonDeducedArgument));
}

// Both alias and inherited guides use the alias deduction rules. Reindex
// parameters referenced by the deductions, then append the remaining
// parameters from the source guide, with their defaults and constraints.
static bool prepareGuideSubstitution(
    Sema &SemaRef, TemplateDecl *Target, FunctionTemplateDecl *F,
    ArrayRef<DeducedTemplateArgument> DeduceResults,
    SmallVectorImpl<NamedDecl *> &FPrimeTemplateParams,
    SmallVectorImpl<TemplateArgument> &TemplateArgsForBuildingFPrime,
    unsigned &FirstUndeducedParamIdx) {
  auto &Context = SemaRef.Context;
  SmallVector<TemplateArgument> DeducedArgs;
  SmallVector<unsigned> NonDeducedTemplateParamsInFIndex;
  // !!NOTE: DeduceResults respects the sequence of template parameters of
  // the deduction guide f.
  for (unsigned Index = 0; Index < DeduceResults.size(); ++Index) {
    const auto &D = DeduceResults[Index];
    if (!IsNonDeducedArgument(D))
      DeducedArgs.push_back(D);
    else
      NonDeducedTemplateParamsInFIndex.push_back(Index);
  }
  auto DeducedAliasTemplateParams =
      TemplateParamsReferencedInTemplateArgumentList(
          SemaRef, Target->getTemplateParameters(), DeducedArgs);
  // All template arguments null by default.
  TemplateArgsForBuildingFPrime.resize(F->getTemplateParameters()->size());

  // Create a template parameter list for the synthesized deduction guide f'.
  //
  // C++ [over.match.class.deduct]p3.2:
  //   If f is a function template, f' is a function template whose template
  //   parameter list consists of all the template parameters of A
  //   (including their default template arguments) that appear in the above
  //   deductions or (recursively) in their default template arguments
  // Store template arguments that refer to the newly-created template
  // parameters, used for building `TemplateArgsForBuildingFPrime`.
  SmallVector<TemplateArgument, 16> TransformedDeducedAliasArgs(
      Target->getTemplateParameters()->size());
  for (unsigned AliasTemplateParamIdx : DeducedAliasTemplateParams) {
    auto *TP =
        Target->getTemplateParameters()->getParam(AliasTemplateParamIdx);
    // Rebuild any internal references to earlier parameters and reindex as
    // we go.
    MultiLevelTemplateArgumentList Args;
    Args.setKind(TemplateSubstitutionKind::Rewrite);
    Args.addOuterTemplateArguments(TransformedDeducedAliasArgs);
    NamedDecl *NewParam = transformTemplateParameter(
        SemaRef, Target->getDeclContext(), TP, Args,
        /*NewIndex=*/FPrimeTemplateParams.size(), getDepthAndIndex(TP).first);
    if (!NewParam)
      return false;
    FPrimeTemplateParams.push_back(NewParam);

    TemplateArgument NewTemplateArgument =
        Context.getInjectedTemplateArg(NewParam);
    TransformedDeducedAliasArgs[AliasTemplateParamIdx] = NewTemplateArgument;
  }
  FirstUndeducedParamIdx = FPrimeTemplateParams.size();

  // To form a deduction guide f' from f, we leverage clang's instantiation
  // mechanism, we construct a template argument list where the template
  // arguments refer to the newly-created template parameters of f', and
  // then apply instantiation on this template argument list to instantiate
  // f, this ensures all template parameter occurrences are updated
  // correctly.
  //
  // The template argument list is formed, in order, from
  //   1) For the template parameters of the alias, the corresponding deduced
  //      template arguments
  //   2) For the non-deduced template parameters of f. the
  //      (rebuilt) template arguments corresponding.
  //
  // Note: the non-deduced template arguments of `f` might refer to arguments
  // deduced in 1), as in a type constraint.
  MultiLevelTemplateArgumentList Args;
  Args.setKind(TemplateSubstitutionKind::Rewrite);
  Args.addOuterTemplateArguments(TransformedDeducedAliasArgs);
  for (unsigned Index = 0; Index < DeduceResults.size(); ++Index) {
    const auto &D = DeduceResults[Index];
    auto *TP = F->getTemplateParameters()->getParam(Index);
    if (IsNonDeducedArgument(D)) {
      // 2): Non-deduced template parameters would be substituted later.
      continue;
    }
    TemplateArgumentLoc Input =
        SemaRef.getTrivialTemplateArgumentLoc(D, QualType(), SourceLocation{});
    TemplateArgumentListInfo Output;
    if (SemaRef.SubstTemplateArguments(Input, Args, Output))
      return false;
    assert(TemplateArgsForBuildingFPrime[Index].isNull() &&
           "InstantiatedArgs must be null before setting");
    // CheckTemplateArgument is necessary for NTTP initializations.
    // FIXME: We may want to call CheckTemplateArguments instead, but we cannot
    // match packs as usual, since packs can appear in the middle of the
    // parameter list of a synthesized CTAD guide. See also the FIXME in
    // test/SemaCXX/cxx20-ctad-type-alias.cpp:test25.
    Sema::CheckTemplateArgumentInfo CTAI;
    for (auto TA : Output.arguments())
      if (SemaRef.CheckTemplateArgument(
              TP, TA, F, F->getLocation(), F->getLocation(),
              /*ArgumentPackIndex=*/-1, CTAI,
              Sema::CheckTemplateArgumentKind::CTAK_Specified))
        return false;
    if (Input.getArgument().getKind() == TemplateArgument::Pack) {
      // We will substitute the non-deduced template arguments with these
      // transformed (unpacked at this point) arguments, where that substitution
      // requires a pack for the corresponding parameter packs.
      TemplateArgsForBuildingFPrime[Index] =
          TemplateArgument::CreatePackCopy(Context, CTAI.SugaredConverted);
    } else {
      assert(Output.arguments().size() == 1);
      TemplateArgsForBuildingFPrime[Index] = CTAI.SugaredConverted[0];
    }
  }

  // Case 2)
  //   ...followed by the template parameters of f that were not deduced
  //   (including their default template arguments)
  for (unsigned FTemplateParamIdx : NonDeducedTemplateParamsInFIndex) {
    auto *TP = F->getTemplateParameters()->getParam(FTemplateParamIdx);
    MultiLevelTemplateArgumentList Args;
    Args.setKind(TemplateSubstitutionKind::Rewrite);
    // We take a shortcut here, it is ok to reuse the
    // TemplateArgsForBuildingFPrime.
    Args.addOuterTemplateArguments(TemplateArgsForBuildingFPrime);
    NamedDecl *NewParam = transformTemplateParameter(
        SemaRef, F->getDeclContext(), TP, Args, FPrimeTemplateParams.size(),
        getDepthAndIndex(TP).first);
    if (!NewParam)
      return false;
    FPrimeTemplateParams.push_back(NewParam);

    assert(TemplateArgsForBuildingFPrime[FTemplateParamIdx].isNull() &&
           "The argument must be null before setting");
    TemplateArgsForBuildingFPrime[FTemplateParamIdx] =
        Context.getInjectedTemplateArg(NewParam);
  }

  return true;
}

// Build deduction guides for a type alias template from the given underlying
// source deduction guide.
CXXDeductionGuideDecl *BuildDeductionGuideForTypeAlias(
    Sema &SemaRef, TypeAliasTemplateDecl *AliasTemplate,
    CXXDeductionGuideDecl *SourceDeductionGuide, SourceLocation Loc) {
  FunctionTemplateDecl *F =
      SourceDeductionGuide->getDescribedFunctionTemplate();
  assert(F && "deduction guide for alias template must be a function template");

  LocalInstantiationScope Scope(SemaRef);
  Sema::NonSFINAEContext _1(SemaRef);
  Sema::InstantiatingTemplate BuildingDeductionGuides(
      SemaRef, AliasTemplate->getLocation(), F,
      Sema::InstantiatingTemplate::BuildingDeductionGuidesTag{});
  if (BuildingDeductionGuides.isInvalid())
    return nullptr;

  auto &Context = SemaRef.Context;
  auto [Template, AliasRhsTemplateArgs] =
      getRHSTemplateDeclAndArgs(SemaRef, AliasTemplate);

  // We need both types desugared, before we continue to perform type deduction.
  // The intent is to get the template argument list 'matched', e.g. in the
  // following case:
  //
  //
  //  template <class T>
  //  struct A {};
  //  template <class T>
  //  using Foo = A<A<T>>;
  //  template <class U = int>
  //  using Bar = Foo<U>;
  //
  // In terms of Bar, we want U (which has the default argument) to appear in
  // the synthesized deduction guide, but U would remain undeduced if we deduced
  // A<A<T>> using Foo<U> directly.
  //
  // Instead, we need to canonicalize both against A, i.e. A<A<T>> and A<A<U>>,
  // such that T can be deduced as U.
  auto RType = SourceDeductionGuide->getReturnType();
  // The (trailing) return type of the deduction guide.
  const auto *FReturnType = RType->getAs<TemplateSpecializationType>();
  if (const auto *ICNT = RType->getAsCanonical<InjectedClassNameType>())
    // implicitly-generated deduction guide.
    FReturnType = cast<TemplateSpecializationType>(
        ICNT->getDecl()->getCanonicalTemplateSpecializationType(
            SemaRef.Context));

  ArrayRef<TemplateArgument> FReturnTemplateArgs;
  if (FReturnType) {
    FReturnTemplateArgs = FReturnType->template_arguments();
  } else if (const auto *RT = RType->getAs<RecordType>()) {
    // If the return type is a non-dependent class template specialization,
    // it might be resolved to a RecordType.
    if (const auto *CTSD = dyn_cast<ClassTemplateSpecializationDecl>(RT->getDecl()))
      FReturnTemplateArgs = CTSD->getTemplateArgs().asArray();
  }
  // An inherited result can be a dependent CC<R>::type. It contributes
  // no deductions until the guide is instantiated for the call.
  if (FReturnTemplateArgs.empty() && !RType->isDependentType() &&
      !RType->isRecordType())
    return nullptr;

  // Deduce template arguments of the deduction guide f from the RHS of
  // the alias.
  //
  // C++ [over.match.class.deduct]p3: ...For each function or function
  // template f in the guides of the template named by the
  // simple-template-id of the defining-type-id, the template arguments
  // of the return type of f are deduced from the defining-type-id of A
  // according to the process in [temp.deduct.type] with the exception
  // that deduction does not fail if not all template arguments are
  // deduced.
  //
  //
  //  template<typename X, typename Y>
  //  f(X, Y) -> f<Y, X>;
  //
  //  template<typename U>
  //  using alias = f<int, U>;
  //
  // The RHS of alias is f<int, U>, we deduced the template arguments of
  // the return type of the deduction guide from it: Y->int, X->U
  sema::TemplateDeductionInfo TDeduceInfo(Loc);
  // Must initialize n elements, this is required by DeduceTemplateArguments.
  SmallVector<DeducedTemplateArgument> DeduceResults(
      F->getTemplateParameters()->size());

  // FIXME: DeduceTemplateArguments stops immediately at the first
  // non-deducible template argument. However, this doesn't seem to cause
  // issues for practice cases, we probably need to extend it to continue
  // performing deduction for rest of arguments to align with the C++
  // standard.
  SemaRef.DeduceTemplateArguments(
      F->getTemplateParameters(), FReturnTemplateArgs,
      AliasRhsTemplateArgs, TDeduceInfo, DeduceResults,
      /*NumberOfArgumentsMustMatch=*/false);

  SmallVector<NamedDecl *> FPrimeTemplateParams;
  SmallVector<TemplateArgument> TemplateArgsForBuildingFPrime;
  // Rewriting a template parameter list is independent of an enclosing pack.
  Sema::ArgPackSubstIndexRAII PackSubstReset(SemaRef, std::nullopt);
  unsigned FirstUndeducedParamIdx;
  if (!prepareGuideSubstitution(SemaRef, AliasTemplate, F, DeduceResults,
                                FPrimeTemplateParams,
                                TemplateArgsForBuildingFPrime,
                                FirstUndeducedParamIdx))
    return nullptr;

  auto *TemplateArgListForBuildingFPrime =
      TemplateArgumentList::CreateCopy(Context, TemplateArgsForBuildingFPrime);
  // Form the f' by substituting the template arguments into f.
  if (auto *FPrime = SemaRef.InstantiateFunctionDeclaration(
          F, TemplateArgListForBuildingFPrime, AliasTemplate->getLocation(),
          Sema::CodeSynthesisContext::BuildingDeductionGuides)) {
    auto *GG = cast<CXXDeductionGuideDecl>(FPrime);

    Expr *IsDeducible = buildIsDeducibleConstraint(
        SemaRef, AliasTemplate, FPrime->getReturnType(), FPrimeTemplateParams);
    Expr *RequiresClause =
        buildAssociatedConstraints(SemaRef, F, AliasTemplate, DeduceResults,
                                   FirstUndeducedParamIdx, IsDeducible);

    TemplateParameterList *FPrimeTemplateParamList = nullptr;
    if (!FPrimeTemplateParams.empty())
      FPrimeTemplateParamList = TemplateParameterList::Create(
          Context, AliasTemplate->getTemplateParameters()->getTemplateLoc(),
          AliasTemplate->getTemplateParameters()->getLAngleLoc(),
          FPrimeTemplateParams,
          AliasTemplate->getTemplateParameters()->getRAngleLoc(),
          /*RequiresClause=*/RequiresClause);

    auto *DGuide = buildDeductionGuide(
        SemaRef, AliasTemplate, FPrimeTemplateParamList,
        GG->getCorrespondingConstructor(), GG->getExplicitSpecifier(),
        GG->getTypeSourceInfo(), AliasTemplate->getBeginLoc(),
        AliasTemplate->getLocation(), AliasTemplate->getEndLoc(),
        F->isImplicit());
    DGuide->setDeductionCandidateKind(GG->getDeductionCandidateKind());
    DGuide->setSourceDeductionGuide(SourceDeductionGuide);
    DGuide->setSourceDeductionGuideKind(
        CXXDeductionGuideDecl::SourceDeductionGuideKind::Alias);
    return DGuide;
  }
  return nullptr;
}

// Resolve the injected-class-name spelling in [over.match.class.deduct],
// e.g. "using G::F::F" for G : F<U, T, int>. Do not guess a base from an
// unrelated dependent qualifier, a hidden name or multiple specializations.
static QualType getInheritedBase(Sema &S, CXXRecordDecl *Derived, QualType QT) {
  for (const auto &Base : Derived->bases())
    if (S.Context.hasSameType(Base.getType(), QT))
      return QT;

  const auto *Name = QT->getAs<DependentNameType>();
  if (!Name)
    return {};
  NestedNameSpecifier Qualifier = Name->getQualifier();
  if (Qualifier.getKind() != NestedNameSpecifier::Kind::Type ||
      S.computeDeclContext(QualType(Qualifier.getAsType(), 0)) != Derived ||
      !Derived->lookup(Name->getIdentifier()).empty())
    return {};

  QualType Found;
  for (const auto &Base : Derived->bases()) {
    auto *Spec = Base.getType()->getAsNonAliasTemplateSpecializationType();
    if (!Spec)
      continue;
    auto *CT = dyn_cast_or_null<ClassTemplateDecl>(
        Spec->getTemplateName().getAsTemplateDecl());
    if (!CT || CT->getIdentifier() != Name->getIdentifier())
      continue;
    if (!Found.isNull())
      return {};
    Found = Base.getType();
  }
  return Found;
}

// Non-template guides need new parameter declarations owned by the new guide.
TypeSourceInfo *cloneGuideType(ASTContext &Context, CXXDeductionGuideDecl *DG,
                               QualType Result, DeclContext *DC) {
  const auto *Proto = DG->getType()->castAs<FunctionProtoType>();
  QualType Type = Context.getFunctionType(Result, Proto->getParamTypes(),
                                         Proto->getExtProtoInfo());
  auto *Info = Context.getTrivialTypeSourceInfo(Type, DG->getLocation());
  auto TL = Info->getTypeLoc().castAs<FunctionProtoTypeLoc>();
  for (unsigned I = 0; I < DG->getNumParams(); ++I) {
    auto *P = DG->getParamDecl(I);
    auto *TSI = Context.getTrivialTypeSourceInfo(P->getType());
    auto *Param = ParmVarDecl::Create(Context, DC, P->getBeginLoc(),
                                      P->getLocation(), nullptr, P->getType(),
                                      TSI, SC_None, nullptr);
    Param->setScopeInfo(0, I);
    if (P->hasDefaultArg())
      Param->setDefaultArg(P->getDefaultArg());
    TL.setParam(I, Param);
  }
  return Info;
}

// Return the arguments as written for packs (argument-list deduction expands
// them), but include omitted defaults for matching the base specialization.
static ArrayRef<TemplateArgument> getGuideArguments(QualType Type) {
  if (auto *T = Type->getAsNonAliasTemplateSpecializationType()) {
    auto Args = T->template_arguments();
    if (auto *Canonical = Type->getAsCanonical<TemplateSpecializationType>()) {
      auto Full = Canonical->template_arguments();
      if (Args.size() < Full.size() &&
          Full.back().getKind() != TemplateArgument::Pack)
        return Full;
    }
    if (auto *R = dyn_cast_or_null<ClassTemplateSpecializationDecl>(
            Type->getAsCXXRecordDecl())) {
      auto Full = R->getTemplateArgs().asArray();
      if (Args.size() < Full.size() &&
          Full.back().getKind() != TemplateArgument::Pack)
        return Full;
    }
    return Args;
  }
  if (auto *R = dyn_cast_or_null<ClassTemplateSpecializationDecl>(
          Type->getAsCXXRecordDecl()))
    return R->getTemplateArgs().asArray();
  return {};
}

// Substitution consumes one slot per template parameter. Deduction, in
// contrast, consumes the flattened argument list of the template-id.
static bool collectGuideArguments(QualType Type, TemplateParameterList *Params,
                                  SmallVectorImpl<TemplateArgument> &Out,
                                  ASTContext &C) {
  auto Args = getGuideArguments(Type);
  unsigned Count = Params->size();
  if (Count && Params->getParam(Count - 1)->isTemplateParameterPack()) {
    if (Args.size() < Count - 1) {
      if (auto *Spec = Type->getAsCanonical<TemplateSpecializationType>())
        Args = Spec->template_arguments();
      if (Args.size() < Count - 1)
        return false;
    }
    Out.append(Args.begin(), Args.begin() + Count - 1);
    auto Tail = Args.drop_front(Count - 1);
    if (Tail.size() == 1 && Tail.front().getKind() == TemplateArgument::Pack)
      Out.push_back(Tail.front());
    else
      Out.push_back(TemplateArgument::CreatePackCopy(C, Tail));
  } else {
    if (Args.size() != Count)
      return false;
    Out.append(Args.begin(), Args.end());
  }
  return true;
}

// [over.match.class.deduct] Match the guide's result R against the direct
// base (the CC<R> step). CheckTemplateIdType fills omitted defaults and
// checks the resulting derived specialization, including its constraints.
static QualType deduceInheritedResult(Sema &S, ClassTemplateDecl *Derived,
                                      QualType Base, QualType Result,
                                      SourceLocation Loc) {
  auto *Params = Derived->getTemplateParameters();
  sema::TemplateDeductionInfo Info(Loc);
  SmallVector<DeducedTemplateArgument> Deduced(Params->size());
  if (S.DeduceTemplateArguments(Params, getGuideArguments(Base),
                                getGuideArguments(Result), Info, Deduced,
                                /*NumberOfArgumentsMustMatch=*/true) !=
      TemplateDeductionResult::Success)
    return {};
  TemplateArgumentListInfo Args(Loc, Loc);
  SmallVector<TemplateArgument> Sugared, Canonical;
  auto Add = [&](TemplateArgument A) {
    Args.addArgument(S.getTrivialTemplateArgumentLoc(A, QualType(), Loc));
    Sugared.push_back(A);
    Canonical.push_back(S.Context.getCanonicalTemplateArgument(A));
  };
  for (unsigned I = 0; I != Deduced.size(); ++I) {
    const TemplateArgument &A = Deduced[I];
    if (A.isNull()) {
      if (llvm::all_of(llvm::drop_begin(Deduced, I),
                       [](const TemplateArgument &V) { return V.isNull(); }))
        break;
      bool HasDefault;
      auto Default = S.SubstDefaultTemplateArgumentIfAvailable(
          Derived, {}, Loc, Loc, Params->getParam(I), Sugared, Canonical,
          HasDefault);
      if (Default.getArgument().isNull())
        return {};
      Add(Default.getArgument());
      continue;
    }
    if (A.getKind() == TemplateArgument::Pack) {
      for (const auto &E : A.pack_elements()) {
        // Argument deduction matches the pattern of a dependent expansion.
        // Restore its ellipsis when forming the derived template-id.
        if (!E.containsUnexpandedParameterPack())
          Add(E);
        else if (E.getKind() == TemplateArgument::Type)
          Add(TemplateArgument(
              S.Context.getPackExpansionType(E.getAsType(), std::nullopt)));
        else if (E.getKind() == TemplateArgument::Expression)
          Add(TemplateArgument(new (S.Context) PackExpansionExpr(
                                   E.getAsExpr(), Loc, std::nullopt),
                               /*IsCanonical=*/false));
        else if (E.getKind() == TemplateArgument::Template)
          Add(TemplateArgument(E.getAsTemplate(), std::nullopt));
        else
          return {};
      }
    } else
      Add(A);
  }
  QualType Return = S.CheckTemplateIdType(ElaboratedTypeKeyword::None,
                                          TemplateName(Derived), Loc, Args,
                                          nullptr, false);
  // Matching does not compare non-deduced operands. In particular A<2, 7>
  // cannot supply a guide for A<N, N + 1> merely because N deduced as 2.
  if (Return.isNull())
    return {};
  SmallVector<TemplateArgument> Subst;
  if (!collectGuideArguments(Return, Params, Subst, S.Context))
    return {};
  MultiLevelTemplateArgumentList Rewrite;
  Rewrite.setKind(TemplateSubstitutionKind::Rewrite);
  Rewrite.addOuterTemplateArguments(Subst);
  QualType Check = S.SubstType(Base, Rewrite, Loc, Derived->getDeclName());
  if (Check.isNull() || !S.Context.hasSameType(Check, Result))
    return {};
  return Return;
}

// Match the complete base pattern, including non-deduced components. A
// deduction alone cannot distinguish e.g. A<N, N+1> from A<N, N+2>.
static ClassTemplatePartialSpecializationDecl *matchInheritedPartial(
    Sema &S, ClassTemplateDecl *Primary, QualType Base, SourceLocation Loc,
    SmallVectorImpl<TemplateArgument> &Args) {
  using Partial = ClassTemplatePartialSpecializationDecl;
  SmallVector<Partial *> Partials;
  Primary->getPartialSpecializations(Partials);
  SmallVector<std::pair<Partial *, SmallVector<TemplateArgument>>> Matches;
  for (auto *PS : Partials) {
    if (PS->isInvalidDecl() || !PS->getTemplateArgsAsWritten())
      continue;
    Sema::SFINAETrap Trap(S);
    LocalInstantiationScope Scope(S);
    auto *Params = PS->getTemplateParameters();
    auto Written = PS->getTemplateArgsAsWritten()->arguments();
    SmallVector<TemplateArgument> Pattern;
    for (const auto &A : Written)
      Pattern.push_back(A.getArgument());
    sema::TemplateDeductionInfo Info(Loc);
    SmallVector<DeducedTemplateArgument> Deduced(Params->size());
    if (S.DeduceTemplateArguments(Params, Pattern, getGuideArguments(Base),
                                  Info, Deduced, true) !=
            TemplateDeductionResult::Success ||
        llvm::any_of(Deduced, IsNonDeducedArgument))
      continue;
    SmallVector<TemplateArgument> Subst(Deduced.begin(), Deduced.end());
    MultiLevelTemplateArgumentList Rewrite;
    Rewrite.setKind(TemplateSubstitutionKind::Rewrite);
    Rewrite.addOuterTemplateArguments(Subst);
    TemplateArgumentListInfo Result(Loc, Loc);
    if (S.SubstTemplateArguments(Written, Rewrite, Result))
      continue;
    QualType T = S.CheckTemplateIdType(ElaboratedTypeKeyword::None,
                                        TemplateName(Primary), Loc, Result,
                                        nullptr, false);
    if (T.isNull() || Trap.hasErrorOccurred() || !S.Context.hasSameType(T, Base))
      continue;
    Matches.emplace_back(PS, std::move(Subst));
  }
  // Require a unique winner; declaration order is not partial ordering.
  for (auto &[PS, Subst] : Matches) {
    if (llvm::all_of(Matches, [&](const auto &M) {
          return M.first == PS ||
                 S.getMoreSpecializedPartialSpecialization(PS, M.first, Loc) ==
                     PS;
        })) {
      Args.append(Subst.begin(), Subst.end());
      return PS;
    }
  }
  return nullptr;
}

// [over.match.class.deduct] If R still depends on the arguments of the
// call, matching it against the base may only succeed after substitution.
// Model the specified CC<R>::type using an ordinary partial specialization.
// This lets normal class template deduction and SFINAE handle non-deduced
// operands and dependent nested names without evaluating them prematurely.
static ClassTemplateDecl *buildInheritedResultTemplate(
    Sema &S, ClassTemplateDecl *Derived, QualType Base, SourceLocation Loc,
    unsigned UsingIndex) {
  auto &C = S.Context;
  auto *DC = Derived->getDeclContext();
  auto *Params = Derived->getTemplateParameters();
  LocalInstantiationScope Scope(S);
  SmallVector<NamedDecl *> PartialParams;
  SmallVector<TemplateArgument> Args, Canonical;
  auto Used = TemplateParamsReferencedInTemplateArgumentList(
      S, Params, TemplateArgument(Base));
  for (unsigned I = 0; I != Params->size(); ++I) {
    NamedDecl *P = Params->getParam(I);
    TemplateArgument A;
    if (!llvm::is_contained(Used, I)) {
      bool HasDefault;
      A = S.SubstDefaultTemplateArgumentIfAvailable(
               Derived, {}, Loc, Loc, P, Args, Canonical, HasDefault)
              .getArgument();
      if (A.isNull())
        return nullptr;
    } else {
      MultiLevelTemplateArgumentList Rewrite;
      Rewrite.setKind(TemplateSubstitutionKind::Rewrite);
      Rewrite.addOuterTemplateArguments(Args);
      auto *Param = transformTemplateParameter(S, DC, P, Rewrite,
                                                PartialParams.size(), 0);
      if (!Param)
        return nullptr;
      if (auto *T = dyn_cast<TemplateTypeParmDecl>(Param))
        T->removeDefaultArgument();
      else if (auto *N = dyn_cast<NonTypeTemplateParmDecl>(Param))
        N->removeDefaultArgument();
      else
        cast<TemplateTemplateParmDecl>(Param)->removeDefaultArgument();
      PartialParams.push_back(Param);
      A = C.getInjectedTemplateArg(Param);
    }
    Args.push_back(A);
    Canonical.push_back(C.getCanonicalTemplateArgument(A));
  }
  if (PartialParams.empty())
    return nullptr;
  MultiLevelTemplateArgumentList Rewrite;
  Rewrite.setKind(TemplateSubstitutionKind::Rewrite);
  Rewrite.addOuterTemplateArguments(Args);
  QualType Pattern = S.SubstType(Base, Rewrite, Loc, Derived->getDeclName());
  if (Pattern.isNull() || !Pattern->isDependentType())
    return nullptr;
  QualType Target = C.getTemplateSpecializationType(
      ElaboratedTypeKeyword::None, TemplateName(Derived), Args, Canonical);
  auto *P = TemplateTypeParmDecl::Create(C, DC, Loc, Loc, 0, 0, nullptr,
                                         /*Typename=*/true, false);
  P->setImplicit();
  auto *TPL = TemplateParameterList::Create(C, Loc, Loc, ArrayRef<NamedDecl *>(P),
                                             Loc, nullptr);
  auto *Name = &C.Idents.get((Twine("__ctad_result_") + Derived->getName() +
                              "_" + Twine(UsingIndex)).str());
  auto *Record = CXXRecordDecl::Create(C, TagTypeKind::Struct, DC, Loc, Loc, Name);
  auto *CC = ClassTemplateDecl::Create(C, DC, Loc, DeclarationName(Name), TPL,
                                       Record);
  Record->setDescribedClassTemplate(CC);
  Record->setImplicit();
  CC->setImplicit();

  auto *PartialTPL = TemplateParameterList::Create(C, Loc, Loc, PartialParams,
                                                   Loc, nullptr);
  TemplateArgument BaseArg(Pattern);
  TemplateArgument CanonicalBase = C.getCanonicalTemplateArgument(BaseArg);
  QualType Injected = C.getCanonicalTemplateSpecializationType(
      ElaboratedTypeKeyword::None, TemplateName(CC), CanonicalBase);
  auto *PS = ClassTemplatePartialSpecializationDecl::Create(
      C, TagTypeKind::Struct, DC, Loc, Loc, PartialTPL, CC, CanonicalBase,
      C.getCanonicalType(Injected), nullptr);
  PS->setImplicit();
  PS->startDefinition();
  TemplateArgumentListInfo Written(Loc, Loc);
  Written.addArgument(S.getTrivialTemplateArgumentLoc(BaseArg, {}, Loc));
  PS->setTemplateArgsAsWritten(Written);
  auto *Member = TypedefDecl::Create(C, PS, Loc, Loc, &C.Idents.get("type"),
                                      C.getTrivialTypeSourceInfo(Target, Loc));
  Member->setImplicit();
  Member->setAccess(AS_public);
  PS->addDecl(Member);
  PS->completeDefinition();
  void *InsertPos = nullptr;
  CC->findPartialSpecialization(CanonicalBase, PartialTPL, InsertPos);
  CC->AddPartialSpecialization(PS, InsertPos);
  // ASTMerge traverses lexical declarations, not the specialization set.
  // Keep both reachable without introducing a user-visible template name.
  DC->addHiddenDecl(CC);
  DC->addHiddenDecl(PS);
  return CC;
}

static QualType inheritedResult(Sema &S, ClassTemplateDecl *Derived,
                                QualType Base, QualType Result,
                                SourceLocation Loc, unsigned UsingIndex,
                                ClassTemplateDecl *&CC) {
  {
    Sema::SFINAETrap Trap(S);
    QualType Return = deduceInheritedResult(S, Derived, Base, Result, Loc);
    if (!Return.isNull() && !Trap.hasErrorOccurred())
      return Return;
  }
  if (!Result->isDependentType())
    return {};
  if (!CC)
    CC = buildInheritedResultTemplate(S, Derived, Base, Loc, UsingIndex);
  if (!CC)
    return {};
  auto &C = S.Context;
  TemplateArgument R(Result);
  QualType Mapping = C.getTemplateSpecializationType(
      ElaboratedTypeKeyword::None, TemplateName(CC), R,
      C.getCanonicalTemplateArgument(R));
  return C.getDependentNameType(ElaboratedTypeKeyword::Typename,
                                 NestedNameSpecifier(Mapping.getTypePtr()),
                                 &C.Idents.get("type"));
}

// Treat the base-specifier as the RHS of an alias template. In particular,
// the parameters of a user-written guide need not have the names, order or
// even the arity of the base class template.
static void inheritUserGuide(Sema &S, ClassTemplateDecl *Derived, QualType Base,
                             CXXDeductionGuideDecl *DG, SourceLocation Loc,
                             unsigned UsingIndex, ClassTemplateDecl *&CC) {
  Sema::SFINAETrap Trap(S);
  LocalInstantiationScope Scope(S);
  ASTContext &C = S.Context;
  auto *F = DG->getDescribedFunctionTemplate();
  auto *Params = Derived->getTemplateParameters();
  TemplateParameterList *GuideParams = nullptr;
  AssociatedConstraint RC;
  CXXDeductionGuideDecl *Signature = DG;
  if (F) {
    sema::TemplateDeductionInfo Info(Loc);
    SmallVector<DeducedTemplateArgument> Deduced(
        F->getTemplateParameters()->size());
    // [over.match.class.deduct] Missing deductions can be supplied by the
    // call. A conflicting deduction instead discards the entire mapping,
    // including earlier arguments that would mask the guide's defaults.
    if (S.DeduceTemplateArguments(F->getTemplateParameters(),
                                  getGuideArguments(DG->getReturnType()),
                                  getGuideArguments(Base), Info, Deduced,
                                  /*NumberOfArgumentsMustMatch=*/false) !=
        TemplateDeductionResult::Success)
      Deduced.assign(Deduced.size(), DeducedTemplateArgument());
    SmallVector<NamedDecl *> NewParams;
    SmallVector<TemplateArgument> Substitutions;
    unsigned FirstUndeduced;
    if (!prepareGuideSubstitution(S, Derived, F, Deduced, NewParams,
                                  Substitutions, FirstUndeduced))
      return;
    auto *Args = TemplateArgumentList::CreateCopy(C, Substitutions);
    Signature = cast_or_null<CXXDeductionGuideDecl>(
        S.InstantiateFunctionDeclaration(
            F, Args, Loc, Sema::CodeSynthesisContext::BuildingDeductionGuides));
    if (!Signature)
      return;
    if (!NewParams.empty())
      GuideParams = TemplateParameterList::Create(
          C, Params->getTemplateLoc(), Params->getLAngleLoc(), NewParams,
          Params->getRAngleLoc(), nullptr);
    MultiLevelTemplateArgumentList Rewrite;
    Rewrite.setKind(TemplateSubstitutionKind::Rewrite);
    Rewrite.addOuterTemplateArguments(Substitutions);
    SmallVector<AssociatedConstraint, 4> Constraints;
    F->getAssociatedConstraints(Constraints);
    for (auto Constraint : Constraints) {
      ExprResult E = S.SubstConstraintExprWithoutSatisfaction(
          const_cast<Expr *>(Constraint.ConstraintExpr), Rewrite);
      if (!E.isUsable())
        return;
      Expr *ExprRC = E.get();
      if (RC)
        ExprRC = BinaryOperator::Create(
            C, const_cast<Expr *>(RC.ConstraintExpr), ExprRC, BO_LAnd,
            C.BoolTy, VK_PRValue, OK_Ordinary, Loc, FPOptionsOverride());
      RC = AssociatedConstraint(ExprRC, Constraint.ArgPackSubstIndex);
    }
  }
  QualType Return = inheritedResult(S, Derived, Base, Signature->getReturnType(),
                                    Loc, UsingIndex, CC);
  if (Return.isNull() || Trap.hasErrorOccurred())
    return;
  auto *Type = cloneGuideType(C, Signature, Return, Derived->getDeclContext());
  auto *Guide = buildDeductionGuide(
      S, Derived, GuideParams, nullptr, Signature->getExplicitSpecifier(), Type,
      Loc, Loc, Loc, /*IsImplicit=*/true, {}, RC);
  Guide->setDeductionCandidateKind(DG->getDeductionCandidateKind());
  Guide->setSourceDeductionGuide(DG);
  Guide->setSourceDeductionGuideKind(
      CXXDeductionGuideDecl::SourceDeductionGuideKind::InheritedConstructor);
}

void DeclareImplicitDeductionGuidesForTypeAlias(
    Sema &SemaRef, TypeAliasTemplateDecl *AliasTemplate, SourceLocation Loc) {
  if (AliasTemplate->isInvalidDecl())
    return;
  auto &Context = SemaRef.Context;
  auto [Template, AliasRhsTemplateArgs] =
      getRHSTemplateDeclAndArgs(SemaRef, AliasTemplate);
  if (!Template)
    return;
  auto SourceDeductionGuides = getSourceDeductionGuides(
      Context.DeclarationNames.getCXXDeductionGuideName(AliasTemplate),
      AliasTemplate->getDeclContext());

  DeclarationNameInfo NameInfo(
      Context.DeclarationNames.getCXXDeductionGuideName(Template), Loc);
  LookupResult Guides(SemaRef, NameInfo, clang::Sema::LookupOrdinaryName);
  SemaRef.LookupQualifiedName(Guides, Template->getDeclContext());
  Guides.suppressDiagnostics();

  for (auto *G : Guides) {
    if (auto *DG = dyn_cast<CXXDeductionGuideDecl>(G)) {
      if (SourceDeductionGuides.contains(DG))
        continue;
      // The deduction guide is a non-template function decl, we just clone it.
      auto *FunctionType = cloneGuideType(Context, DG, DG->getReturnType(),
                                          AliasTemplate->getDeclContext());
      auto *Transformed = cast<CXXDeductionGuideDecl>(buildDeductionGuide(
          SemaRef, AliasTemplate, /*TemplateParams=*/nullptr,
          /*Constructor=*/nullptr, DG->getExplicitSpecifier(), FunctionType,
          AliasTemplate->getBeginLoc(), AliasTemplate->getLocation(),
          AliasTemplate->getEndLoc(), DG->isImplicit()));
      Transformed->setSourceDeductionGuide(DG);
      Transformed->setSourceDeductionGuideKind(
          CXXDeductionGuideDecl::SourceDeductionGuideKind::Alias);

      // FIXME: Here the synthesized deduction guide is not a templated
      // function. Per [dcl.decl]p4, the requires-clause shall be present only
      // if the declarator declares a templated function, a bug in standard?
      AssociatedConstraint Constraint(buildIsDeducibleConstraint(
          SemaRef, AliasTemplate, Transformed->getReturnType(), {}));
      if (const AssociatedConstraint &RC = DG->getTrailingRequiresClause()) {
        auto Conjunction = SemaRef.BuildBinOp(
            SemaRef.getCurScope(), SourceLocation{},
            BinaryOperatorKind::BO_LAnd, const_cast<Expr *>(RC.ConstraintExpr),
            const_cast<Expr *>(Constraint.ConstraintExpr));
        if (!Conjunction.isInvalid()) {
          Constraint.ConstraintExpr = Conjunction.getAs<Expr>();
          Constraint.ArgPackSubstIndex = RC.ArgPackSubstIndex;
        }
      }
      Transformed->setTrailingRequiresClause(Constraint);
      continue;
    }
    FunctionTemplateDecl *F = dyn_cast<FunctionTemplateDecl>(G);
    if (!F || SourceDeductionGuides.contains(F->getTemplatedDecl()))
      continue;
    // The **aggregate** deduction guides are handled in a different code path
    // (DeclareAggregateDeductionGuideFromInitList), which involves the tricky
    // cache.
    auto *DGuide = cast<CXXDeductionGuideDecl>(F->getTemplatedDecl());
    if (DGuide->getDeductionCandidateKind() == DeductionCandidate::Aggregate)
      continue;

    BuildDeductionGuideForTypeAlias(SemaRef, AliasTemplate, DGuide, Loc);
  }
}

// Build an aggregate deduction guide for a type alias template.
CXXDeductionGuideDecl *DeclareAggregateDeductionGuideForTypeAlias(
    Sema &SemaRef, TypeAliasTemplateDecl *AliasTemplate,
    MutableArrayRef<QualType> ParamTypes, SourceLocation Loc) {
  TemplateDecl *RHSTemplate =
      getRHSTemplateDeclAndArgs(SemaRef, AliasTemplate).first;
  if (!RHSTemplate)
    return nullptr;

  llvm::SmallVector<TypedefNameDecl *> TypedefDecls;
  llvm::SmallVector<QualType> NewParamTypes;
  ExtractTypeForDeductionGuide TypeAliasTransformer(SemaRef, TypedefDecls);
  for (QualType P : ParamTypes) {
    QualType Type = TypeAliasTransformer.TransformType(P);
    if (Type.isNull())
      return nullptr;
    NewParamTypes.push_back(Type);
  }

  auto *RHSDeductionGuide = SemaRef.DeclareAggregateDeductionGuideFromInitList(
      RHSTemplate, NewParamTypes, Loc);
  if (!RHSDeductionGuide)
    return nullptr;

  for (TypedefNameDecl *TD : TypedefDecls)
    TD->setDeclContext(RHSDeductionGuide);

  return BuildDeductionGuideForTypeAlias(SemaRef, AliasTemplate,
                                         RHSDeductionGuide, Loc);
}

} // namespace

CXXDeductionGuideDecl *Sema::DeclareAggregateDeductionGuideFromInitList(
    TemplateDecl *Template, MutableArrayRef<QualType> ParamTypes,
    SourceLocation Loc) {
  llvm::FoldingSetNodeID ID;
  ID.AddPointer(Template);
  for (auto &T : ParamTypes)
    T.getCanonicalType().Profile(ID);
  unsigned Hash = ID.ComputeHash();

  auto Found = AggregateDeductionCandidates.find(Hash);
  if (Found != AggregateDeductionCandidates.end())
    return Found->getSecond();

  if (auto *AliasTemplate = llvm::dyn_cast<TypeAliasTemplateDecl>(Template)) {
    if (auto *GD = DeclareAggregateDeductionGuideForTypeAlias(
            *this, AliasTemplate, ParamTypes, Loc)) {
      GD->setDeductionCandidateKind(DeductionCandidate::Aggregate);
      AggregateDeductionCandidates[Hash] = GD;
      return GD;
    }
  }

  if (CXXRecordDecl *DefRecord =
          cast<CXXRecordDecl>(Template->getTemplatedDecl())->getDefinition()) {
    if (TemplateDecl *DescribedTemplate =
            DefRecord->getDescribedClassTemplate())
      Template = DescribedTemplate;
  }

  DeclContext *DC = Template->getDeclContext();
  if (DC->isDependentContext())
    return nullptr;

  ConvertConstructorToDeductionGuideTransform Transform(
      *this, cast<ClassTemplateDecl>(Template));
  if (!isCompleteType(Loc, Transform.DeducedType))
    return nullptr;

  // In case we were expanding a pack when we attempted to declare deduction
  // guides, turn off pack expansion for everything we're about to do.
  ArgPackSubstIndexRAII SubstIndex(*this, std::nullopt);
  // Create a template instantiation record to track the "instantiation" of
  // constructors into deduction guides.
  InstantiatingTemplate BuildingDeductionGuides(
      *this, Loc, Template,
      Sema::InstantiatingTemplate::BuildingDeductionGuidesTag{});
  if (BuildingDeductionGuides.isInvalid())
    return nullptr;

  ClassTemplateDecl *Pattern =
      Transform.NestedPattern ? Transform.NestedPattern : Transform.Template;
  ContextRAII SavedContext(*this, Pattern->getTemplatedDecl());

  CXXDeductionGuideDecl *GD = Transform.buildSimpleDeductionGuide(ParamTypes);
  SavedContext.pop();
  GD->setDeductionCandidateKind(DeductionCandidate::Aggregate);
  AggregateDeductionCandidates[Hash] = GD;
  return GD;
}

void Sema::DeclareImplicitDeductionGuides(TemplateDecl *Template,
                                          SourceLocation Loc) {
  if (auto *AliasTemplate = llvm::dyn_cast<TypeAliasTemplateDecl>(Template)) {
    DeclareImplicitDeductionGuidesForTypeAlias(*this, AliasTemplate, Loc);
    return;
  }
  CXXRecordDecl *DefRecord =
      dyn_cast_or_null<CXXRecordDecl>(Template->getTemplatedDecl());
  if (!DefRecord)
    return;
  if (const CXXRecordDecl *Definition = DefRecord->getDefinition()) {
    if (TemplateDecl *DescribedTemplate =
            Definition->getDescribedClassTemplate())
      Template = DescribedTemplate;
  }

  DeclContext *DC = Template->getDeclContext();
  if (DC->isDependentContext())
    return;

  ConvertConstructorToDeductionGuideTransform Transform(
      *this, cast<ClassTemplateDecl>(Template));
  if (!isCompleteType(Loc, Transform.DeducedType))
    return;

  ClassTemplateDecl *Pattern =
      Transform.NestedPattern ? Transform.NestedPattern : Transform.Template;
  const bool Refresh =
      hasDeclaredDeductionGuides(Transform.DeductionGuideName, DC);
  if (Refresh) {
    // A forward-declared primary template has no DefinitionData; accessing
    // getNumBases() on it dereferences null. It cannot carry inherited
    // constructor guides either, so only defined records need refreshing.
    CXXRecordDecl *PatternDef = Pattern->getTemplatedDecl()->getDefinition();
    if (!getLangOpts().CPlusPlus23 || !PatternDef || !PatternDef->getNumBases())
      return;
  }

  // In case we were expanding a pack when we attempted to declare deduction
  // guides, turn off pack expansion for everything we're about to do.
  ArgPackSubstIndexRAII SubstIndex(*this, std::nullopt);
  // Create a template instantiation record to track the "instantiation" of
  // constructors into deduction guides.
  InstantiatingTemplate BuildingDeductionGuides(
      *this, Loc, Template,
      Sema::InstantiatingTemplate::BuildingDeductionGuidesTag{});
  if (BuildingDeductionGuides.isInvalid())
    return;

  // Convert declared constructors into deduction guide templates.
  // FIXME: Skip constructors for which deduction must necessarily fail (those
  // for which some class template parameter without a default argument never
  // appears in a deduced context).
  ContextRAII SavedContext(*this, Pattern->getTemplatedDecl());
  if (!Refresh) {
    llvm::SmallPtrSet<NamedDecl *, 8> ProcessedCtors;
    bool AddedAny = false;
    for (NamedDecl *D : LookupConstructors(Pattern->getTemplatedDecl())) {
      D = D->getUnderlyingDecl();
      if (D->isInvalidDecl() || D->isImplicit())
        continue;

      D = cast<NamedDecl>(D->getCanonicalDecl());

      // Within C++20 modules, we may have multiple same constructors in
      // multiple same RecordDecls. And it doesn't make sense to create
      // duplicated deduction guides for the duplicated constructors.
      if (ProcessedCtors.count(D))
        continue;

      auto *FTD = dyn_cast<FunctionTemplateDecl>(D);
      auto *CD =
          dyn_cast_or_null<CXXConstructorDecl>(FTD ? FTD->getTemplatedDecl() : D);
      // Class-scope explicit specializations (MS extension) do not result in
      // deduction guides.
      if (!CD || (!FTD && CD->isFunctionTemplateSpecialization()))
        continue;

      // Cannot make a deduction guide when unparsed arguments are present.
      if (llvm::any_of(CD->parameters(), [](ParmVarDecl *P) {
            return !P || P->hasUnparsedDefaultArg();
          }))
        continue;

      ProcessedCtors.insert(D);
      Transform.transformConstructor(FTD, CD);
      AddedAny = true;
    }

    // Inheriting constructors does not declare a constructor of the derived
    // class. Its hypothetical default guide still participates in deduction.
    if (!AddedAny)
      Transform.buildSimpleDeductionGuide({});
    Transform.buildSimpleDeductionGuide(Transform.DeducedType)
        ->setDeductionCandidateKind(DeductionCandidate::Copy);
  }

  // P2582R1: derive guides in the context of each direct base specialization.
  // A constructor may contribute different parameter types through two bases.
  if (getLangOpts().CPlusPlus23) {
    CXXRecordDecl *DerivedDef = Pattern->getTemplatedDecl();
    unsigned UsingIndex = 0;
    for (Decl *Child : DerivedDef->decls()) {
      auto *UUVD = dyn_cast<UnresolvedUsingValueDecl>(Child);
      if (!UUVD || UUVD->getDeclName().getNameKind() !=
                       DeclarationName::CXXConstructorName)
        continue;
      ++UsingIndex;
      TypeLoc QTL = UUVD->getQualifierLoc().getAsTypeLoc();
      if (!QTL)
        continue;
      QualType QT = getInheritedBase(*this, DerivedDef, QTL.getType());
      if (QT.isNull())
        continue;
      if (Transform.NestedPattern) {
        QT = SubstType(QT, Transform.OuterInstantiationArgs, UUVD->getLocation(),
                       UUVD->getDeclName());
        if (QT.isNull())
          continue;
      }
      auto *TST = QT->getAsNonAliasTemplateSpecializationType();
      if (!TST)
        continue;
      SmallVector<TemplateArgument> EnclosingArgs;
      auto *BaseCT = dyn_cast_or_null<ClassTemplateDecl>(
          TST->getTemplateName().getAsTemplateDecl());
      if (!BaseCT) {
        // Outer<U>::template Base<T> has two independent levels, even
        // when U and T have the same index in their original declarations.
        auto *Name = TST->getTemplateName().getAsDependentTemplateName();
        if (!Name || !Name->getName().getIdentifier() ||
            Name->getQualifier().getKind() != NestedNameSpecifier::Kind::Type)
          continue;
        QualType Outer(Name->getQualifier().getAsType(), 0);
        auto *Spec = Outer->getAsNonAliasTemplateSpecializationType();
        if (!Spec)
          continue;
        auto *OuterCT = dyn_cast_or_null<ClassTemplateDecl>(
            Spec->getTemplateName().getAsTemplateDecl());
        if (!OuterCT)
          continue;
        auto *Def = OuterCT->getTemplatedDecl()->getDefinition();
        if (!Def || !collectGuideArguments(Outer, OuterCT->getTemplateParameters(),
                                           EnclosingArgs, Context))
          continue;
        for (auto *D : Def->lookup(Name->getName().getIdentifier())) {
          if (auto *CT = dyn_cast<ClassTemplateDecl>(D)) {
            BaseCT = CT;
            break;
          }
        }
      }
      if (!BaseCT ||
          BaseCT->getCanonicalDecl() == Transform.Template->getCanonicalDecl())
        continue;
      TemplateParameterList *BaseParams = BaseCT->getTemplateParameters();
      unsigned BaseParamDepth = BaseParams->getDepth();
      if (BaseParamDepth != unsigned(!EnclosingArgs.empty()))
        continue;
      auto AsGuide = [](NamedDecl *D) {
        if (auto *FT = dyn_cast<FunctionTemplateDecl>(D))
          D = FT->getTemplatedDecl();
        return dyn_cast<CXXDeductionGuideDecl>(D);
      };
      // Refresh intermediate bases first: a new guide can be visible to a
      // later use of the most-derived class even without a use of the base.
      auto *Primary = BaseCT->getTemplatedDecl()->getDefinition();
      if (Primary && !BaseParamDepth &&
          !llvm::any_of(CodeSynthesisContexts, [&](const auto &Entry) {
            return Entry.Kind == CodeSynthesisContext::BuildingDeductionGuides &&
                   Entry.Entity == BaseCT;
          }))
        DeclareImplicitDeductionGuides(BaseCT, Loc);

      using SourceKind = CXXDeductionGuideDecl::SourceDeductionGuideKind;
      DeclarationName DGName =
          Context.DeclarationNames.getCXXDeductionGuideName(BaseCT);
      ClassTemplateDecl *ResultTemplate = nullptr;
      llvm::SmallPtrSet<const CXXDeductionGuideDecl *, 4> NewGuides;
      if (Refresh) {
        // Guides declared after the first deduction are visible to later
        // uses. Compare their source declarations for this particular using,
        // then feed the new guides through the original transformation.
        if (BaseParamDepth)
          continue;
        llvm::SmallPtrSet<const CXXDeductionGuideDecl *, 4> ExistingSources;
        for (NamedDecl *D : DC->lookup(Transform.DeductionGuideName)) {
          auto *G = AsGuide(D);
          if (!G || !G->getSourceDeductionGuide() ||
              G->getSourceDeductionGuideKind() != SourceKind::InheritedConstructor ||
              G->getBeginLoc() != UUVD->getLocation())
            continue;
          ExistingSources.insert(G->getSourceDeductionGuide());
          // Reuse the mapping for this using-declaration if a newly visible
          // guide also needs a dependent return type.
          if (auto *R = dyn_cast<DependentNameType>(G->getReturnType())) {
            auto *T = R->getQualifier().getAsType();
            auto *Spec = T ? T->getAs<TemplateSpecializationType>() : nullptr;
            if (Spec)
              ResultTemplate = dyn_cast_or_null<ClassTemplateDecl>(
                  Spec->getTemplateName().getAsTemplateDecl());
          }
        }
        for (NamedDecl *D : BaseCT->getDeclContext()->lookup(DGName)) {
          auto *DG = AsGuide(D);
          if (DG && !DG->getCorrespondingConstructor() &&
              DG->getDeductionCandidateKind() != DeductionCandidate::Copy &&
              (!DG->isImplicit() || DG->getSourceDeductionGuide()) &&
              !DG->isInvalidDecl() && isVisible(DG) &&
              !ExistingSources.contains(DG))
            NewGuides.insert(DG);
        }
        if (NewGuides.empty())
          continue;
      }
      SmallVector<TemplateArgument> PrimaryArgs;
      if (!collectGuideArguments(QT, BaseParams, PrimaryArgs, Context))
        continue;
      SmallVector<AssociatedConstraint, 2> BaseConstraints;
      BaseParams->getAssociatedConstraints(BaseConstraints);
      if (!Refresh) {
        llvm::SmallDenseMap<const CXXConstructorDecl *,
                            CXXDeductionGuideDecl *, 4> Origins;
        for (NamedDecl *D : BaseCT->getDeclContext()->lookup(DGName)) {
          auto *G = AsGuide(D);
          if (G && G->getCorrespondingConstructor() &&
              G->getSourceDeductionGuideKind() == SourceKind::None)
            Origins[G->getCorrespondingConstructor()->getCanonicalDecl()] = G;
        }
        SmallVector<CXXDeductionGuideDecl *> PrimaryGuides;
        auto AddConstructors = [&](CXXRecordDecl *BaseDef,
                                   ArrayRef<TemplateArgument> ConstructorArgs,
                                   ArrayRef<AssociatedConstraint> Constraints,
                                   ArrayRef<CXXDeductionGuideDecl *> Existing) {
          if (!BaseDef)
            return;
          llvm::SmallPtrSet<NamedDecl *, 8> SeenBaseCtors;
          for (NamedDecl *BD : LookupConstructors(BaseDef)) {
            BD = BD->getUnderlyingDecl();
            if (!BD || BD->isInvalidDecl() || BD->isImplicit())
              continue;
            BD = cast<NamedDecl>(BD->getCanonicalDecl());
            if (SeenBaseCtors.count(BD))
              continue;
            auto *FTD = dyn_cast<FunctionTemplateDecl>(BD);
            auto *CD = dyn_cast_or_null<CXXConstructorDecl>(
                FTD ? FTD->getTemplatedDecl() : BD);
            if (!CD || (!FTD && CD->isFunctionTemplateSpecialization()))
              continue;
            if (llvm::any_of(CD->parameters(), [](ParmVarDecl *P) {
                  return !P || P->hasUnparsedDefaultArg();
                }))
              continue;
            SeenBaseCtors.insert(BD);
            SFINAETrap Trap(*this);
            auto *Guide = Transform.transformConstructor(
                FTD, CD, Constraints, ConstructorArgs, nullptr, EnclosingArgs,
                UUVD->getLocation(), Existing);
            if (Guide) {
              if (BaseDef == Primary)
                PrimaryGuides.push_back(Guide);
              Guide->setSourceDeductionGuide(Origins.lookup(CD));
              Guide->setSourceDeductionGuideKind(SourceKind::InheritedConstructor);
            }
          }
        };

        // CTAD starts with the guides of the primary template. Choosing a
        // partial specialization for construction must not hide those guides.
        AddConstructors(Primary, PrimaryArgs, BaseConstraints, {});
        SmallVector<TemplateArgument> PartialArgs;
        if (!BaseParamDepth)
          if (auto *PS = matchInheritedPartial(*this, BaseCT, QT, Loc,
                                               PartialArgs)) {
            SmallVector<AssociatedConstraint, 2> Constraints;
            PS->getAssociatedConstraints(Constraints);
            AddConstructors(PS->getDefinition(), PartialArgs, Constraints,
                            PrimaryGuides);
          }
      }

      for (NamedDecl *DGD : BaseCT->getDeclContext()->lookup(DGName)) {
        auto *DGFT = dyn_cast<FunctionTemplateDecl>(DGD);
        auto *DG = AsGuide(DGD);
        if (!DG || (Refresh && !NewGuides.contains(DG)) ||
            DG->isInvalidDecl() || !DG->getTypeSourceInfo() ||
            !isVisible(DG))
          continue;
        // [over.match.class.deduct] A copy deduction candidate remains a
        // copy candidate in the alias set. It must also participate when a
        // user-declared constructor precludes aggregate deduction.
        if (DG->getDeductionCandidateKind() == DeductionCandidate::Copy) {
          SFINAETrap Trap(*this);
          QualType Param = QT;
          if (DG->getSourceDeductionGuideKind() ==
              SourceKind::InheritedConstructor) {
            MultiLevelTemplateArgumentList Rewrite;
            Rewrite.setKind(TemplateSubstitutionKind::Rewrite);
            Rewrite.addOuterTemplateArguments(PrimaryArgs);
            Param = SubstType(DG->getParamDecl(0)->getType(), Rewrite, Loc,
                              Transform.DeductionGuideName);
          }
          if (!Param.isNull() && !Trap.hasErrorOccurred()) {
            if (auto *Copy = Transform.buildSimpleDeductionGuide(
                    Param, UUVD->getLocation())) {
              Copy->setDeductionCandidateKind(DeductionCandidate::Copy);
              Copy->setSourceDeductionGuide(DG);
              Copy->setSourceDeductionGuideKind(SourceKind::InheritedConstructor);
            }
          }
          continue;
        }
        if (DG->isImplicit() &&
            DG->getSourceDeductionGuideKind() != SourceKind::InheritedConstructor)
          continue;
        if (!DG->getCorrespondingConstructor()) {
          if (!BaseParamDepth)
            inheritUserGuide(*this, Transform.Template, QT, DG,
                             UUVD->getLocation(), UsingIndex, ResultTemplate);
        } else if (DGFT) {
          auto *Ctor = DG->getCorrespondingConstructor();
          unsigned ParamCount = DGFT->getTemplateParameters()->size();
          if (!BaseParamDepth && Ctor && ParamCount >= BaseParams->size()) {
            SFINAETrap Trap(*this);
            auto *CtorTemplate = ParamCount > BaseParams->size() ? DGFT : nullptr;
            if (auto *Inherited = Transform.transformConstructor(
                    CtorTemplate, Ctor, BaseConstraints, PrimaryArgs, DG, {},
                    UUVD->getLocation())) {
              Inherited->setSourceDeductionGuide(DG);
              Inherited->setSourceDeductionGuideKind(
                  SourceKind::InheritedConstructor);
            }
          }
        }
      }
    }
  }

  SavedContext.pop();
}
