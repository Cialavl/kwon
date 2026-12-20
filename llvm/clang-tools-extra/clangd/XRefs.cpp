//===--- XRefs.cpp -----------------------------------------------*- C++-*-===//
//
// Part of the LLVM Project, under the Apache License v2.0 with LLVM Exceptions.
// See https://llvm.org/LICENSE.txt for license information.
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
//
//===----------------------------------------------------------------------===//
#include "XRefs.h"
#include "AST.h"
#include "Compiler.h"
#include "FindSymbols.h"
#include "FindTarget.h"
#include "Headers.h"
#include "IncludeCleaner.h"
#include "ParsedAST.h"
#include "Protocol.h"
#include "Quality.h"
#include "Selection.h"
#include "SourceCode.h"
#include "clang-include-cleaner/Analysis.h"
#include "clang-include-cleaner/Types.h"
#include "index/Index.h"
#include "index/Merge.h"
#include "index/Ref.h"
#include "index/Relation.h"
#include "index/SymbolCollector.h"
#include "index/SymbolID.h"
#include "index/SymbolLocation.h"
#include "support/Logger.h"
#include "support/ThreadsafeFS.h"
#include "clang/AST/ASTContext.h"
#include "clang/AST/ASTTypeTraits.h"
#include "clang/AST/Attr.h"
#include "clang/AST/Attrs.inc"
#include "clang/AST/Decl.h"
#include "clang/AST/DeclCXX.h"
#include "clang/AST/DeclFriend.h"
#include "clang/AST/DeclObjC.h"
#include "clang/AST/DeclTemplate.h"
#include "clang/AST/DeclVisitor.h"
#include "clang/AST/ExprCXX.h"
#include "clang/AST/RecursiveASTVisitor.h"
#include "clang/AST/Stmt.h"
#include "clang/AST/StmtCXX.h"
#include "clang/AST/StmtVisitor.h"
#include "clang/AST/Type.h"
#include "clang/Basic/Builtins.h"
#include "clang/Basic/LLVM.h"
#include "clang/Basic/SourceLocation.h"
#include "clang/Basic/SourceManager.h"
#include "clang/Frontend/FrontendActions.h"
#include "clang/Basic/TokenKinds.h"
#include "clang/Frontend/FrontendAction.h"
#include "clang/Index/IndexDataConsumer.h"
#include "clang/Index/IndexSymbol.h"
#include "clang/Index/IndexingAction.h"
#include "clang/Index/IndexingOptions.h"
#include "clang/Lex/HeaderSearch.h"
#include "clang/Lex/HeaderSearchOptions.h"
#include "clang/Lex/Lexer.h"
#include "clang/Lex/PreprocessorOptions.h"
#include "clang/Sema/HeuristicResolver.h"
#include "clang/Tooling/CompilationDatabase.h"
#include "clang/Tooling/Inclusions/StandardLibrary.h"
#include "clang/Tooling/Syntax/Tokens.h"
#include "clang/UnifiedSymbolResolution/USRGeneration.h"
#include "llvm/ADT/ArrayRef.h"
#include "llvm/ADT/DenseMap.h"
#include "llvm/ADT/DenseSet.h"
#include "llvm/ADT/STLExtras.h"
#include "llvm/ADT/ScopeExit.h"
#include "llvm/ADT/SmallVector.h"
#include "llvm/ADT/StringRef.h"
#include "llvm/Support/Casting.h"
#include "llvm/Support/Error.h"
#include "llvm/Support/ErrorHandling.h"
#include "llvm/Support/Path.h"
#include "llvm/Support/raw_ostream.h"
#include <algorithm>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <vector>

namespace clang {
namespace clangd {
static bool systemHeader(ParsedAST &AST);
static const Expr *stdUnaryArgument(const Expr *E, StringRef Name);

namespace {

// Returns the single definition of the entity declared by D, if visible.
// In particular:
// - for non-redeclarable kinds (e.g. local vars), return D
// - for kinds that allow multiple definitions (e.g. namespaces), return nullptr
// Kinds of nodes that always return nullptr here will not have definitions
// reported by locateSymbolAt().
const NamedDecl *getDefinition(const NamedDecl *D) {
  assert(D);
  // A TU-local alias is already a definition. Its USR can be shared by
  // aliases in anonymous namespaces in unrelated implementation units.
  if (isa<TypedefNameDecl>(D) && D->isInAnonymousNamespace())
    return D;
  // Decl has one definition that we can find.
  if (const auto *TD = dyn_cast<TagDecl>(D))
    return TD->getDefinition();
  if (const auto *VD = dyn_cast<VarDecl>(D))
    return VD->getDefinition();
  if (const auto *FD = dyn_cast<FunctionDecl>(D))
    return FD->getDefinition();
  if (const auto *CTD = dyn_cast<ClassTemplateDecl>(D))
    if (const auto *RD = CTD->getTemplatedDecl())
      return RD->getDefinition();
  if (const auto *MD = dyn_cast<ObjCMethodDecl>(D)) {
    if (MD->isThisDeclarationADefinition())
      return MD;
    // Look for the method definition inside the implementation decl.
    auto *DeclCtx = cast<Decl>(MD->getDeclContext());
    if (DeclCtx->isInvalidDecl())
      return nullptr;

    if (const auto *CD = dyn_cast<ObjCContainerDecl>(DeclCtx))
      if (const auto *Impl = getCorrespondingObjCImpl(CD))
        return Impl->getMethod(MD->getSelector(), MD->isInstanceMethod());
  }
  if (const auto *CD = dyn_cast<ObjCContainerDecl>(D))
    return getCorrespondingObjCImpl(CD);
  // Only a single declaration is allowed.
  if (isa<ValueDecl>(D) || isa<TemplateTypeParmDecl>(D) ||
      isa<TemplateTemplateParmDecl>(D)) // except cases above
    return D;
  // Multiple definitions are allowed.
  return nullptr; // except cases above
}

void logIfOverflow(const SymbolLocation &Loc) {
  if (Loc.Start.hasOverflow() || Loc.End.hasOverflow())
    log("Possible overflow in symbol location: {0}", Loc);
}

// Convert a SymbolLocation to LSP's Location.
// TUPath is used to resolve the path of URI.
std::optional<Location> toLSPLocation(const SymbolLocation &Loc,
                                      llvm::StringRef TUPath) {
  if (!Loc)
    return std::nullopt;
  auto LSPLoc = indexToLSPLocation(Loc, TUPath);
  if (!LSPLoc) {
    elog("{0}", LSPLoc.takeError());
    return std::nullopt;
  }
  logIfOverflow(Loc);
  return *LSPLoc;
}

SymbolLocation toIndexLocation(const Location &Loc, std::string &URIStorage) {
  SymbolLocation SymLoc;
  URIStorage = Loc.uri.uri();
  SymLoc.FileURI = URIStorage.c_str();
  SymLoc.Start.setLine(Loc.range.start.line);
  SymLoc.Start.setColumn(Loc.range.start.character);
  SymLoc.End.setLine(Loc.range.end.line);
  SymLoc.End.setColumn(Loc.range.end.character);
  return SymLoc;
}

// Returns the preferred location between an AST location and an index location.
SymbolLocation getPreferredLocation(const Location &ASTLoc,
                                    const SymbolLocation &IdxLoc,
                                    std::string &Scratch) {
  // Also use a mock symbol for the index location so that other fields (e.g.
  // definition) are not factored into the preference.
  Symbol ASTSym, IdxSym;
  ASTSym.ID = IdxSym.ID = SymbolID("mock_symbol_id");
  ASTSym.CanonicalDeclaration = toIndexLocation(ASTLoc, Scratch);
  IdxSym.CanonicalDeclaration = IdxLoc;
  auto Merged = mergeSymbol(ASTSym, IdxSym);
  return Merged.CanonicalDeclaration;
}

std::vector<std::pair<const NamedDecl *, DeclRelationSet>>
getDeclAtPositionWithRelations(ParsedAST &AST, SourceLocation Pos,
                               DeclRelationSet Relations,
                               ASTNodeKind *NodeKind = nullptr) {
  unsigned Offset = AST.getSourceManager().getDecomposedSpellingLoc(Pos).second;
  std::vector<std::pair<const NamedDecl *, DeclRelationSet>> Result;
  auto ResultFromTree = [&](SelectionTree ST) {
    if (const SelectionTree::Node *N = ST.commonAncestor()) {
      if (NodeKind)
        *NodeKind = N->ASTNode.getNodeKind();
      // Attributes don't target decls, look at the
      // thing it's attached to.
      // We still report the original NodeKind!
      // This makes the `override` hack work.
      if (N->ASTNode.get<Attr>() && N->Parent)
        N = N->Parent;
      // The alias declaration owns two distinct names. As in
      // findExplicitReferences(), keep an intermediate alias if written.
      if (const auto *Alias = N->ASTNode.get<NamespaceAliasDecl>()) {
        const auto &SM = AST.getSourceManager();
        auto *Tok = syntax::spelledIdentifierTouching(Pos, AST.getTokens());
        if (Tok && SM.getSpellingLoc(Alias->getTargetNameLoc()) ==
                       Tok->location()) {
          Result.emplace_back(Alias->getAliasedNamespace(), DeclRelationSet{});
          return true;
        }
      }
      llvm::copy_if(allTargetDecls(N->ASTNode, AST.getHeuristicResolver()),
                    std::back_inserter(Result),
                    [&](auto &Entry) { return !(Entry.second & ~Relations); });
      // At the start of T::member the second empty selection may hit T.
      // An unresolved right-hand name still owns its token. Leave the
      // result empty so the caller can consult actual instantiations.
      if (Result.empty()) {
        // At f(^bad), a single-token recovery expression owns the identifier.
        // Retrying the other side of the cursor would select the call's '('
        // and report f even though Sema found no binding for bad.
        if (auto *E = N->ASTNode.get<RecoveryExpr>();
            E && E->subExpressions().empty() && E->getBeginLoc() == Pos &&
            E->getEndLoc() == Pos)
          if (auto *T = syntax::spelledIdentifierTouching(Pos, AST.getTokens());
              T && T->location() == Pos)
            return true;
        if (auto *Ref = N->ASTNode.get<DependentScopeDeclRefExpr>())
          if (Ref->getLocation() == Pos)
            return true;
        if (auto *TL = N->ASTNode.get<TypeLoc>())
          if (auto Dep = TL->getAs<DependentNameTypeLoc>())
            if (Dep.getNameLoc() == Pos)
              return true;
      }
    }
    return !Result.empty();
  };
  SelectionTree::createEach(AST.getASTContext(), AST.getTokens(), Offset,
                            Offset, ResultFromTree);
  return Result;
}

std::vector<const NamedDecl *>
getDeclAtPosition(ParsedAST &AST, SourceLocation Pos, DeclRelationSet Relations,
                  ASTNodeKind *NodeKind = nullptr) {
  std::vector<const NamedDecl *> Result;
  for (auto &Entry :
       getDeclAtPositionWithRelations(AST, Pos, Relations, NodeKind))
    Result.push_back(Entry.first);
  return Result;
}

// Returns the deepest CallExpr whose selection-tree commonAncestor is the call
// itself at `Loc` (i.e. the cursor lands on the call's parens area, not on a
// child like the callee identifier or an argument). Returns null otherwise.
const CallExpr *findEnclosingCallAt(ParsedAST &AST, SourceLocation Loc) {
  unsigned Offset = AST.getSourceManager().getDecomposedSpellingLoc(Loc).second;
  const CallExpr *Found = nullptr;
  SelectionTree::createEach(AST.getASTContext(), AST.getTokens(), Offset,
                            Offset, [&](SelectionTree ST) {
                              if (const SelectionTree::Node *N =
                                      ST.commonAncestor())
                                Found = N->ASTNode.get<CallExpr>();
                              return true;
                            });
  return Found;
}

// Expects Loc to be a SpellingLocation, will bail out otherwise as it can't
// figure out a filename.
std::optional<Location> makeLocation(const ASTContext &AST, SourceLocation Loc,
                                     llvm::StringRef TUPath) {
  const auto &SM = AST.getSourceManager();
  const auto F = SM.getFileEntryRefForID(SM.getFileID(Loc));
  if (!F)
    return std::nullopt;
  auto FilePath = getCanonicalPath(*F, SM.getFileManager());
  if (!FilePath) {
    log("failed to get path!");
    return std::nullopt;
  }
  Location L;
  L.uri = URIForFile::canonicalize(*FilePath, TUPath);
  // We call MeasureTokenLength here as TokenBuffer doesn't store spelled tokens
  // outside the main file.
  auto TokLen = Lexer::MeasureTokenLength(Loc, SM, AST.getLangOpts());
  L.range = halfOpenToRange(
      SM, CharSourceRange::getCharRange(Loc, Loc.getLocWithOffset(TokLen)));
  return L;
}

// Treat #included files as symbols, to enable go-to-definition on them.
std::optional<LocatedSymbol> locateFileReferent(const Position &Pos,
                                                ParsedAST &AST,
                                                llvm::StringRef MainFilePath) {
  for (auto &Inc : AST.getIncludeStructure().MainFileIncludes) {
    if (!Inc.Resolved.empty() && Inc.HashLine == Pos.line) {
      LocatedSymbol File;
      File.Name = std::string(llvm::sys::path::filename(Inc.Resolved));
      File.PreferredDeclaration = {
          URIForFile::canonicalize(Inc.Resolved, MainFilePath), Range{}};
      File.Definition = File.PreferredDeclaration;
      // We're not going to find any further symbols on #include lines.
      return File;
    }
  }
  return std::nullopt;
}

// Macros are simple: there's no declaration/definition distinction.
// As a consequence, there's no need to look them up in the index either.
std::optional<LocatedSymbol>
locateMacroReferent(const syntax::Token &TouchedIdentifier, ParsedAST &AST,
                    llvm::StringRef MainFilePath,
                    bool *Predefined = nullptr) {
  if (auto M = locateMacroAt(TouchedIdentifier, AST.getPreprocessor())) {
    if (auto Loc =
            makeLocation(AST.getASTContext(), M->NameLoc, MainFilePath)) {
      LocatedSymbol Macro;
      Macro.Name = std::string(M->Name);
      Macro.PreferredDeclaration = *Loc;
      Macro.Definition = std::move(Loc);
      Macro.ID = getSymbolID(M->Name, M->Info, AST.getSourceManager());
      return Macro;
    }
    if (Predefined)
      *Predefined = AST.getSourceManager().isWrittenInBuiltinFile(M->NameLoc);
  }
  return std::nullopt;
}

// A wrapper around `Decl::getCanonicalDecl` to support cases where Clang's
// definition of a canonical declaration doesn't match up to what a programmer
// would expect. For example, Objective-C classes can have three types of
// declarations:
//
// - forward declaration(s): @class MyClass;
// - true declaration (interface definition): @interface MyClass ... @end
// - true definition (implementation): @implementation MyClass ... @end
//
// Clang will consider the forward declaration to be the canonical declaration
// because it is first. We actually want the class definition if it is
// available since that is what a programmer would consider the primary
// declaration to be.
const NamedDecl *getPreferredDecl(const NamedDecl *D) {
  // FIXME: Canonical declarations of some symbols might refer to built-in
  // decls with possibly-invalid source locations (e.g. global new operator).
  // In such cases we should pick up a redecl with valid source location
  // instead of failing.
  D = llvm::cast<NamedDecl>(D->getCanonicalDecl());

  // In MS compatibility mode an implicit typedef can precede the actual
  // typedef in the runtime headers. Only follow Clang's redeclaration chain.
  if (D->isImplicit() && D->getLocation().isInvalid() &&
      D->getASTContext().getLangOpts().MSVCCompat)
    if (const auto *TD = dyn_cast<TypedefNameDecl>(D))
      for (const auto *Redecl : TD->redecls())
        if (!Redecl->isImplicit() && !Redecl->isInvalidDecl() &&
            Redecl->getLocation().isValid() && Redecl->getLocation().isFileID())
          return Redecl;

  // Prefer Objective-C class/protocol definitions over the forward declaration.
  if (const auto *ID = dyn_cast<ObjCInterfaceDecl>(D))
    if (const auto *DefinitionID = ID->getDefinition())
      return DefinitionID;
  if (const auto *PD = dyn_cast<ObjCProtocolDecl>(D))
    if (const auto *DefinitionID = PD->getDefinition())
      return DefinitionID;

  return D;
}

std::vector<LocatedSymbol> findImplementors(llvm::DenseSet<SymbolID> IDs,
                                            RelationKind Predicate,
                                            const SymbolIndex *Index,
                                            llvm::StringRef MainFilePath) {
  if (IDs.empty() || !Index)
    return {};
  static constexpr trace::Metric FindImplementorsMetric(
      "find_implementors", trace::Metric::Counter, "case");
  switch (Predicate) {
  case RelationKind::BaseOf:
    FindImplementorsMetric.record(1, "find-base");
    break;
  case RelationKind::OverriddenBy:
    FindImplementorsMetric.record(1, "find-override");
    break;
  }

  RelationsRequest Req;
  Req.Predicate = Predicate;
  llvm::DenseSet<SymbolID> SeenIDs;
  llvm::DenseSet<SymbolID> Queue = std::move(IDs);
  std::vector<LocatedSymbol> Results;
  while (!Queue.empty()) {
    Req.Subjects = std::move(Queue);
    Queue = {};
    Index->relations(Req, [&](const SymbolID &Subject, const Symbol &Object) {
      if (!SeenIDs.insert(Object.ID).second)
        return;
      Queue.insert(Object.ID);
      auto DeclLoc =
          indexToLSPLocation(Object.CanonicalDeclaration, MainFilePath);
      if (!DeclLoc) {
        elog("Find overrides: {0}", DeclLoc.takeError());
        return;
      }
      Results.emplace_back();
      Results.back().Name = Object.Name.str();
      Results.back().PreferredDeclaration = *DeclLoc;
      auto DefLoc = indexToLSPLocation(Object.Definition, MainFilePath);
      if (!DefLoc) {
        elog("Failed to convert location: {0}", DefLoc.takeError());
        return;
      }
      Results.back().Definition = *DefLoc;
    });
  }
  return Results;
}

// Given LocatedSymbol results derived from the AST, query the index to obtain
// definitions and preferred declarations.
void enhanceLocatedSymbolsFromIndex(llvm::MutableArrayRef<LocatedSymbol> Result,
                                    const SymbolIndex *Index,
                                    llvm::StringRef MainFilePath) {
  LookupRequest QueryRequest;
  llvm::DenseMap<SymbolID, unsigned> ResultIndex;
  for (unsigned I = 0; I < Result.size(); ++I) {
    if (auto ID = Result[I].ID) {
      ResultIndex.try_emplace(ID, I);
      QueryRequest.IDs.insert(ID);
    }
  }
  if (!Index || QueryRequest.IDs.empty())
    return;
  std::string Scratch;
  Index->lookup(QueryRequest, [&](const Symbol &Sym) {
    auto &R = Result[ResultIndex.lookup(Sym.ID)];

    // A live AST can see the exact declaration in an included header or
    // interface. A merged index may only have the out-of-line definition,
    // or still point at a prior draft of the same file.
    if (R.PreferredDeclaration.uri.file() != MainFilePath ||
        (R.Definition && *R.Definition != R.PreferredDeclaration)) {
      if (!R.Definition)
        R.Definition = toLSPLocation(Sym.Definition, MainFilePath);
      return;
    }

    if (R.Definition) { // from AST
      // Special case: if the AST yielded a definition, then it may not be
      // the right *declaration*. Prefer the one from the index.
      if (auto Loc = toLSPLocation(Sym.CanonicalDeclaration, MainFilePath))
        R.PreferredDeclaration = *Loc;

      // We might still prefer the definition from the index, e.g. for
      // generated symbols.
      if (auto Loc = toLSPLocation(
              getPreferredLocation(*R.Definition, Sym.Definition, Scratch),
              MainFilePath))
        R.Definition = *Loc;
    } else {
      R.Definition = toLSPLocation(Sym.Definition, MainFilePath);

      // Use merge logic to choose AST or index declaration.
      if (auto Loc = toLSPLocation(
              getPreferredLocation(R.PreferredDeclaration,
                                   Sym.CanonicalDeclaration, Scratch),
              MainFilePath))
        R.PreferredDeclaration = *Loc;
    }
  });
}

bool objcMethodIsTouched(const SourceManager &SM, const ObjCMethodDecl *OMD,
                         SourceLocation Loc) {
  unsigned NumSels = OMD->getNumSelectorLocs();
  for (unsigned I = 0; I < NumSels; ++I)
    if (SM.getSpellingLoc(OMD->getSelectorLoc(I)) == Loc)
      return true;
  return false;
}

// Reject impossible arities without performing overload resolution. A pack
// expansion or explicit object parameter makes positional counting unsafe.
static bool acceptsArguments(const FunctionDecl &FD, unsigned Count) {
  if (llvm::any_of(FD.parameters(), [](const ParmVarDecl *P) {
        return P->isExplicitObjectParameter() || P->isParameterPack();
      }))
    return true;
  return Count >= FD.getMinRequiredArguments() &&
         (FD.isVariadic() || Count <= FD.getNumParams());
}

static bool acceptsArguments(const FunctionDecl &FD, const CallExpr &Call) {
  return llvm::any_of(
             Call.arguments(),
             [](const Expr *E) { return E && isa<PackExpansionExpr>(E); }) ||
         acceptsArguments(FD, Call.getNumArgs());
}

// std::apply([](auto &&...xs) { f(std::forward<Ts>(xs)...); }, tuple)
// introduces a second, unrelated template parameter pack for the lambda.
// Only relate the packs when the tuple actually has the shape tuple<Ts...>.
static bool forwardsTuplePack(const SelectionTree::Node *N, const Expr *Arg,
                              QualType T, ParsedAST &AST) {
  auto *Ref = dyn_cast<DeclRefExpr>(Arg);
  auto *Param = Ref ? dyn_cast<ParmVarDecl>(Ref->getDecl()) : nullptr;
  if (!Param || !Param->isParameterPack() ||
      !T->containsUnexpandedParameterPack())
    return false;
  for (; N; N = N->Parent) {
    auto *Call = N->ASTNode.get<CallExpr>();
    if (!Call || Call->getNumArgs() != 2)
      continue;
    auto *L = dyn_cast<LambdaExpr>(Call->getArg(0)->IgnoreParenImpCasts());
    if (!L || L->getCallOperator()->getNumParams() != 1 ||
        L->getCallOperator()->getParamDecl(0) != Param)
      continue;
    auto *Apply = dyn_cast<UnresolvedLookupExpr>(
        Call->getCallee()->IgnoreParenImpCasts());
    if (!Apply || Apply->requiresADL() || !Apply->getNumDecls() ||
        !llvm::all_of(Apply->decls(), [](const NamedDecl *D) {
          return D->isInStdNamespace() && D->getIdentifier() &&
                 D->getName() == "apply";
        }))
      return false;
    const Expr *Tuple = Call->getArg(1)->IgnoreParenImpCasts();
    if (auto *Moved = stdUnaryArgument(Tuple, "move"))
      Tuple = Moved->IgnoreParenImpCasts();
    auto Type = AST.getHeuristicResolver()->resolveExprToType(Tuple);
    if (Type.isNull())
      return false;
    auto *Spec =
        Type.getNonReferenceType()->getAs<TemplateSpecializationType>();
    auto *TD = Spec ? Spec->getTemplateName().getAsTemplateDecl() : nullptr;
    if (!TD || !TD->isInStdNamespace() || !TD->getIdentifier() ||
        TD->getName() != "tuple" || Spec->template_arguments().size() != 1)
      return false;
    const auto &A = Spec->template_arguments().front();
    auto *Pack = A.getKind() == TemplateArgument::Type
                     ? A.getAsType()->getAs<PackExpansionType>()
                     : nullptr;
    return Pack && AST.getASTContext().hasSameType(Pack->getPattern(), T);
  }
  return false;
}

// Resolve the non-deduced self parameter used by MS STL assignment
// operators. Preserve the reference target's qualifiers on its default.
static QualType defaultedIdentityObject(QualType T, ASTContext &Ctx) {
  auto *S = T->getAs<TemplateSpecializationType>();
  if (!S || !S->isTypeAlias() || S->template_arguments().size() != 1)
    return {};
  auto *D = S->getTemplateName().getAsTemplateDecl();
  const auto &Arg = S->template_arguments().front();
  if (!D || !D->isInStdNamespace() || !D->getIdentifier() ||
      D->getName() != "_Identity_t" || Arg.getKind() != TemplateArgument::Type)
    return {};
  auto Object = Arg.getAsType().getNonReferenceType();
  auto *P = Object->getAs<TemplateTypeParmType>();
  auto *Param = P ? P->getDecl() : nullptr;
  if (!Param || !Param->hasDefaultArgument())
    return {};
  return Ctx.getQualifiedType(
      Param->getDefaultArgument().getArgument().getAsType(),
      Object.getQualifiers());
}

// For forward<T>(obj.member) and forward<T>(obj.accessor()), an lvalue
// alone is insufficient: conversion to a different T can produce a temporary.
// Follow only dot access from a named object and require all viable accessors
// to return an lvalue reference to the same type.
static bool forwardsMemberLValue(const Expr *Arg, QualType T, ParsedAST &AST) {
  const auto *Call = dyn_cast<CallExpr>(Arg);
  if (Call && Call->getNumArgs())
    return false;
  struct Step {
    DeclarationName Name;
    const CXXDependentScopeMemberExpr *Dependent;
  };
  SmallVector<Step, 2> Path;
  const Expr *Base = Call ? Call->getCallee()->IgnoreParenImpCasts() : Arg;
  while (!isa<DeclRefExpr>(Base)) {
    if (auto *M = dyn_cast<CXXDependentScopeMemberExpr>(Base)) {
      if (M->isArrow() || M->isImplicitAccess() || M->getQualifier())
        return false;
      Path.push_back({M->getMember(), M});
      Base = M->getBase();
    } else if (auto *M = dyn_cast<UnresolvedMemberExpr>(Base)) {
      if (M->isArrow() || M->isImplicitAccess() || M->getQualifier())
        return false;
      Path.push_back({M->getMemberName(), nullptr});
      Base = M->getBase();
    } else if (auto *M = dyn_cast<MemberExpr>(Base)) {
      if (M->isArrow() || M->isImplicitAccess() || M->getQualifier())
        return false;
      Path.push_back({M->getMemberDecl()->getDeclName(), nullptr});
      Base = M->getBase();
    } else {
      return false;
    }
    Base = Base->IgnoreParenImpCasts();
  }
  if (Path.empty() || !Base->isLValue())
    return false;

  auto &Ctx = AST.getASTContext();
  HeuristicResolver Resolver(Ctx);
  QualType Object = Base->getType();
  if (auto Default = defaultedIdentityObject(Object, Ctx); !Default.isNull())
    Object = Default;

  // Resolve typename Container<Ts...>::element against the same receiver.
  // Keep the alias in the declaring template's context for comparison.
  const CXXRecordDecl *AliasOwner = nullptr;
  if (auto *DN = T->getAs<DependentNameType>()) {
    auto Q = DN->getQualifier();
    if (Q.getKind() != NestedNameSpecifier::Kind::Type ||
        !Ctx.hasSameUnqualifiedType(QualType(Q.getAsType(), 0), Object))
      return false;
    auto Found = Resolver.resolveDependentNameType(DN);
    auto *Alias =
        Found.size() == 1 ? dyn_cast<TypedefNameDecl>(Found[0]) : nullptr;
    if (!Alias ||
        !(AliasOwner = dyn_cast<CXXRecordDecl>(Alias->getDeclContext())))
      return false;
    T = Alias->getUnderlyingType();
  }

  SmallVector<const TemplateSpecializationType *, 2> Owners;
  for (const auto &S : llvm::reverse(Path)) {
    auto *RD =
        dyn_cast_or_null<CXXRecordDecl>(Resolver.resolveTypeToTagDecl(Object));
    if (!RD)
      return false;
    std::vector<const NamedDecl *> Members;
    if (auto *Def = RD->getDefinition())
      Members = Resolver.lookupDependentName(
          Def, S.Name, [](const NamedDecl *) { return true; });
    else if (S.Dependent)
      Members = Resolver.resolveMemberExpr(S.Dependent);
    QualType Next;
    const CXXRecordDecl *Parent = nullptr;
    for (auto *D : Members) {
      QualType Result;
      if (Call && &S == &Path.front()) {
        auto *M = dyn_cast<CXXMethodDecl>(D);
        if (!M)
          return false;
        if (!acceptsArguments(*M, *Call) || M->getRefQualifier() == RQ_RValue)
          continue;
        if (!M->getReturnType()->isLValueReferenceType())
          return false;
        Result = M->getReturnType()->getPointeeType();
      } else if (auto *F = dyn_cast<FieldDecl>(D)) {
        if (F->isBitField())
          return false;
        Result = F->getType().getNonReferenceType();
      } else {
        return false;
      }
      if (!Next.isNull() && (D->getDeclContext() != Parent ||
                             !Ctx.hasSameUnqualifiedType(Next, Result)))
        return false;
      Parent = dyn_cast<CXXRecordDecl>(D->getDeclContext());
      Next = Result;
    }
    if (!Parent || Next.isNull())
      return false;
    auto *Spec = Object->getAs<TemplateSpecializationType>();
    if (Owners.empty() && AliasOwner) {
      if (AliasOwner != Parent)
        return false;
      Spec = nullptr;
    } else if (Spec) {
      // A partial specialization can reorder or wrap parameters. Its
      // parameter indices do not describe the arguments of the primary.
      auto *Primary = Parent->getDescribedClassTemplate();
      auto *TD = Spec->getTemplateName().getAsTemplateDecl();
      if (!Primary || !TD ||
          TD->getCanonicalDecl() != Primary->getCanonicalDecl())
        return false;
    }
    Owners.push_back(Spec);
    Object = Next;
  }
  // Follow direct type parameters from the innermost member back to the
  // original object without instantiating templates during navigation.
  for (auto *Spec : llvm::reverse(Owners)) {
    if (!Spec)
      continue;
    auto *P = Object->getAs<TemplateTypeParmType>();
    auto *Template = Spec->getTemplateName().getAsTemplateDecl();
    if (!P || P->isParameterPack() ||
        P->getDepth() != Template->getTemplateParameters()->getDepth() ||
        P->getIndex() >= Spec->template_arguments().size())
      return false;
    const auto &A = Spec->template_arguments()[P->getIndex()];
    if (A.getKind() != TemplateArgument::Type)
      return false;
    Object = A.getAsType().getNonReferenceType();
  }
  return Ctx.hasSameUnqualifiedType(Object, T.getNonReferenceType());
}

// A dependent call can still rule out some lookup results before substitution.
// std::forward's remove_reference_t<T>&& is not a forwarding reference. Only
// narrow the pair when both the value category and the matching type are known.
// Dependent call lookup can retain both f<Index> and f<Type> overloads.
// Check only the explicit prefix. In particular, don't guess the length of
// an unexpanded pack or try to perform deduction in the navigation path.
static bool acceptsTemplateArguments(const FunctionDecl &FD,
                                     const OverloadExpr &Lookup) {
  const auto *Template = FD.getDescribedFunctionTemplate();
  if (!Template || !Lookup.hasExplicitTemplateArgs())
    return true;
  const auto &Params = *Template->getTemplateParameters();
  for (auto [Param, Loc] : llvm::zip(Params, Lookup.template_arguments())) {
    const auto &Arg = Loc.getArgument();
    if (Param->isParameterPack() || Arg.isPackExpansion())
      break;
    if (Arg.getKind() == TemplateArgument::Type &&
        isa<NonTypeTemplateParmDecl>(Param))
      return false;
    if ((Arg.getKind() == TemplateArgument::Expression ||
         Arg.getKind() == TemplateArgument::Integral) &&
        isa<TemplateTypeParmDecl>(Param))
      return false;
  }
  return true;
}

// The elements may still be dependent even when the enclosing template and
// the value category are fixed. Only narrow qualified, index-based std::get
// when an exact object parameter exists. Keep ADL and unknown packs intact.
static const ClassTemplateDecl *objectTemplate(QualType T) {
  T = T.getNonReferenceType().getCanonicalType();
  if (const auto *Spec = T->getAs<TemplateSpecializationType>())
    return dyn_cast_or_null<ClassTemplateDecl>(
        Spec->getTemplateName().getAsTemplateDecl());
  if (const auto *RD = T->getAsCXXRecordDecl()) {
    if (auto *Spec = dyn_cast<ClassTemplateSpecializationDecl>(RD))
      return Spec->getSpecializedTemplate();
    return RD->getDescribedClassTemplate();
  }
  return nullptr;
}

// HeuristicResolver can merge the return types of two cv overloads. For
// an implicit call, use the enclosing method's object to distinguish them.
// Only use this for an otherwise identical pair returning references.
static QualType implicitAccessorResult(const Expr *Base,
                                       const SelectionTree::Node *N,
                                       ASTContext &Ctx) {
  auto *Call = dyn_cast<CallExpr>(Base->IgnoreParenImpCasts());
  if (!Call || Call->getNumArgs() || !Call->isTypeDependent())
    return {};
  auto *U = dyn_cast<UnresolvedMemberExpr>(
      Call->getCallee()->IgnoreParenImpCasts());
  if (!U || !U->isImplicitAccess() || U->getNumDecls() != 2)
    return {};
  auto It = U->decls_begin();
  auto *A = dyn_cast<CXXMethodDecl>(*It);
  auto *B = dyn_cast<CXXMethodDecl>(*++It);
  auto Simple = [](const CXXMethodDecl *M) {
    return M && M->isImplicitObjectMemberFunction() && !M->isVolatile() &&
           !M->getNumParams() && !M->isVariadic() && !M->isDeleted() &&
           M->getRefQualifier() == RQ_None && !M->getTrailingRequiresClause() &&
           M->getReturnType()->isLValueReferenceType();
  };
  if (!Simple(A) || !Simple(B) || A->getParent() != B->getParent() ||
      A->isConst() == B->isConst() ||
      !Ctx.hasSameUnqualifiedType(A->getReturnType().getNonReferenceType(),
                                  B->getReturnType().getNonReferenceType()))
    return {};
  for (; N; N = N->Parent)
    if (auto *F = N->ASTNode.get<FunctionDecl>()) {
      auto *M = dyn_cast<CXXMethodDecl>(F);
      if (!M || M->getParent() != A->getParent() ||
          !M->isImplicitObjectMemberFunction() || M->isVolatile())
        return {};
      return (M->isConst() == A->isConst() ? A : B)->getReturnType()
          .getNonReferenceType();
    }
  return {};
}

static void narrowIndexedGet(
    const CallExpr &Call,
    std::vector<std::pair<const NamedDecl *, DeclRelationSet>> &Candidates) {
  auto *Lookup =
      dyn_cast<UnresolvedLookupExpr>(Call.getCallee()->IgnoreParenImpCasts());
  if (!Lookup || Lookup->requiresADL() || Call.getNumArgs() != 1 ||
      !Lookup->getName().isIdentifier() ||
      Lookup->getQualifier().getKind() != NestedNameSpecifier::Kind::Namespace ||
      (Lookup->getName().getAsString() != "get" &&
       Lookup->getName().getAsString() != "get_if") ||
      Lookup->getNumTemplateArgs() != 1)
    return;
  auto *NS = dyn_cast<NamespaceDecl>(
      Lookup->getQualifier().getAsNamespaceAndPrefix().Namespace);
  if (!NS || !NS->isStdNamespace())
    return;
  const auto &Index = Lookup->template_arguments().front().getArgument();
  if (Index.isPackExpansion() ||
      (Index.getKind() != TemplateArgument::Expression &&
       Index.getKind() != TemplateArgument::Integral))
    return;
  auto *Arg = Call.getArg(0)->IgnoreParenImpCasts();
  auto *Moved = stdUnaryArgument(Arg, "move");
  auto T = (Moved ? Moved : Arg)->getType().getNonReferenceType();
  const bool Pointer = Lookup->getName().getAsString() == "get_if";
  if (Pointer) {
    if (!T->isPointerType())
      return;
    T = T->getPointeeType();
  }
  auto *Family = objectTemplate(T);
  if (!Family || !Family->isInStdNamespace() || !Family->getIdentifier() ||
      !llvm::StringSwitch<bool>(Family->getName())
           .Cases({"tuple", "pair", "array", "variant"}, true)
           .Default(false))
    return;
  auto Exact = [&](const auto &Item) {
    auto *FD = Item.first->getUnderlyingDecl()->getAsFunction();
    if (!FD || !FD->isInStdNamespace() || FD->getNumParams() != 1)
      return false;
    auto Param = FD->getParamDecl(0)->getType();
    if (Pointer) {
      if (!Param->isPointerType())
        return false;
      auto Pointee = Param->getPointeeType();
      auto *Owner = objectTemplate(Pointee);
      return Owner && Owner->getCanonicalDecl() == Family->getCanonicalDecl() &&
             Pointee.getCVRQualifiers() == T.getCVRQualifiers();
    }
    auto *Owner = objectTemplate(Param);
    return Owner && Owner->getCanonicalDecl() == Family->getCanonicalDecl() &&
           Param->isReferenceType() &&
           Param->isLValueReferenceType() == (!Moved && Arg->isLValue()) &&
           Param.getNonReferenceType().getCVRQualifiers() ==
               T.getCVRQualifiers();
  };
  if (llvm::any_of(Candidates, Exact))
    llvm::erase_if(Candidates, [&](const auto &C) { return !Exact(C); });
}

// Keep the alternatives in a dependent std::conditional_t. Desugaring it
// first erases the two useful types in favor of a dependent ::type.
static bool conditionalBranches(QualType T,
                                llvm::function_ref<void(QualType)> Visit) {
  const auto *S = T.isNull() ? nullptr : T->getAs<TemplateSpecializationType>();
  auto *Alias = S && S->isTypeAlias() ? S->getTemplateName().getAsTemplateDecl()
                                      : nullptr;
  if (!Alias || !T->isDependentType() || !Alias->isInStdNamespace() ||
      !Alias->getIdentifier() || Alias->getName() != "conditional_t" ||
      S->template_arguments().size() != 3)
    return false;
  const auto &Condition = S->template_arguments().front();
  if (Condition.getKind() != TemplateArgument::Expression ||
      !Condition.getAsExpr()->isValueDependent())
    return false;
  for (const auto &A : S->template_arguments().drop_front())
    if (A.getKind() == TemplateArgument::Type &&
        !conditionalBranches(A.getAsType(), Visit))
      Visit(A.getAsType());
  return true;
}

// Dependent calls defer ADL. For an injected class name we can still inspect
// its own hidden friends. Do not guess conversions or choose between ties.
static const FunctionDecl *exactHiddenFriend(const CallExpr &Call,
                                             ASTContext &Ctx) {
  auto *L =
      dyn_cast<UnresolvedLookupExpr>(Call.getCallee()->IgnoreParenImpCasts());
  if (!L || !L->requiresADL() || L->hasExplicitTemplateArgs() ||
      L->getQualifier() || !Call.isTypeDependent() ||
      Call.containsUnexpandedParameterPack() ||
      llvm::any_of(L->decls(), [](const NamedDecl *D) {
        return !isa<FunctionTemplateDecl>(D->getUnderlyingDecl());
      }))
    return nullptr;
  const FunctionDecl *Found = nullptr;
  for (auto *Arg : Call.arguments()) {
    auto *RD = Arg->getType()->getAsCXXRecordDecl();
    if (!RD || !RD->isDependentContext() || !(RD = RD->getDefinition()))
      continue;
    for (auto *Friend : RD->friends()) {
      auto *F = dyn_cast_or_null<FunctionDecl>(Friend->getFriendDecl());
      if (!F || F->getDeclName() != L->getName() || F->isDeleted() ||
          F->isInvalidDecl() || F->getDescribedFunctionTemplate() ||
          F->isVariadic() || F->getNumParams() != Call.getNumArgs() ||
          F->getTrailingRequiresClause())
        continue;
      bool Exact = true;
      for (unsigned I = 0; I != Call.getNumArgs(); ++I) {
        QualType Param = F->getParamDecl(I)->getType();
        auto *A = Call.getArg(I);
        if (isa<PackExpansionExpr>(A) ||
            F->getParamDecl(I)->isParameterPack() ||
            !Ctx.hasSameType(Param.getNonReferenceType(), A->getType()) ||
            (Param->isReferenceType() &&
             Param->isLValueReferenceType() != A->isLValue())) {
          Exact = false;
          break;
        }
      }
      if (!Exact)
        continue;
      if (Found && Found->getCanonicalDecl() != F->getCanonicalDecl())
        return nullptr;
      Found = F;
    }
  }
  return Found;
}

// Qualified std::swap does not perform ADL. A pointer or known object family
// cannot match the array overload or an unrelated container overload.
// Keep deduction open for forwarding code with unconstrained operands.
static const FunctionDecl *qualifiedSwap(
    ParsedAST &AST, const CallExpr &Call,
    ArrayRef<std::pair<const NamedDecl *, DeclRelationSet>> Candidates) {
  const auto *L =
      dyn_cast<UnresolvedLookupExpr>(Call.getCallee()->IgnoreParenImpCasts());
  if (!L || L->requiresADL() || L->hasExplicitTemplateArgs() ||
      Call.getNumArgs() != 2 || !L->getName().isIdentifier() ||
      L->getName().getAsString() != "swap" ||
      L->getQualifier().getKind() != NestedNameSpecifier::Kind::Namespace ||
      !L->getQualifier()
           .getAsNamespaceAndPrefix()
           .Namespace->getNamespace()
           ->isStdNamespace())
    return nullptr;

  const ClassTemplateDecl *Family = nullptr;
  bool Known = false;
  for (const Expr *A : Call.arguments()) {
    QualType T = A->getType().getNonReferenceType();
    if (T->isDependentType() && !T->isPointerType() && !objectTemplate(T)) {
      QualType Resolved = AST.getHeuristicResolver()->resolveExprToType(A);
      if (!Resolved.isNull())
        T = Resolved.getNonReferenceType();
    }
    if (T->isArrayType() || T.isConstQualified() || isa<PackExpansionExpr>(A))
      return nullptr;
    if (auto *CT = objectTemplate(T)) {
      if (Family && Family != CT->getCanonicalDecl())
        return nullptr;
      Family = CT->getCanonicalDecl();
      Known = true;
    } else if (T->isScalarType() || T->isEnumeralType())
      Known = true;
  }
  if (!Known)
    return nullptr;
  const FunctionDecl *Generic = nullptr;
  for (const auto &C : Candidates) {
    auto *F = C.first->getUnderlyingDecl()->getAsFunction();
    if (!F || !F->isInStdNamespace() || F->getNumParams() != 2)
      continue;
    QualType P = F->getParamDecl(0)->getType();
    if (P->isLValueReferenceType() &&
        P.getNonReferenceType()->isTemplateTypeParmType() &&
        AST.getASTContext().hasSameType(P, F->getParamDecl(1)->getType())) {
      if (Generic && F->getCanonicalDecl() != Generic->getCanonicalDecl())
        return nullptr;
      Generic = F;
    } else if (!P.getNonReferenceType()->isArrayType()) {
      auto *CT = objectTemplate(P);
      // A non-template overload such as swap(thread&, thread&) cannot
      // accept pointers or a specialization of a different class template.
      if (!CT && P.getNonReferenceType()->isRecordType() &&
          !P->isDependentType())
        continue;
      if (!CT || CT->getCanonicalDecl() == Family)
        return nullptr;
    }
  }
  return Generic;
}

static bool possibleCallee(const NamedDecl &D, const CallExpr &Call,
                           const SelectionTree::Node *N, ParsedAST &AST) {
  const auto *FD = D.getUnderlyingDecl()->getAsFunction();
  if (!FD)
    return true;
  if (!acceptsArguments(*FD, Call))
    return false;
  if (const auto *Lookup =
          dyn_cast<OverloadExpr>(Call.getCallee()->IgnoreParenImpCasts()))
    if (!acceptsTemplateArguments(*FD, *Lookup))
      return false;
  // These standard adapters cannot pass an empty argument pack to invoke.
  // mem_fn needs an object and both transform views require positive arity.
  if (FD->getIdentifier() && FD->getName() == "invoke" &&
      FD->isInStdNamespace() && FD->getNumParams() == 1 &&
      !FD->getParamDecl(0)->isParameterPack() && Call.getNumArgs() == 2 &&
      isa<PackExpansionExpr>(Call.getArg(1)) && systemHeader(AST)) {
    for (auto *P = N; P; P = P->Parent) {
      auto *R = P->ASTNode.get<CXXRecordDecl>();
      if (!R || !R->getIdentifier())
        continue;
      if (R->isInStdNamespace() && R->getName() == "_Mem_fn")
        return false;
      auto *NS = dyn_cast<NamespaceDecl>(R->getDeclContext());
      if (NS && NS->isInStdNamespace() && NS->getIdentifier() &&
          NS->getName() == "ranges" &&
          (R->getName() == "zip_transform_view" ||
           R->getName() == "adjacent_transform_view"))
        return false;
    }
  }
  // std::addressof(const T&&) is a deleted guard against temporaries.
  // A dependent, well-formed call cannot select that overload. Keep
  // direct references to deleted declarations and other overload sets.
  if (FD->isDeleted() && FD->getIdentifier() && FD->isInStdNamespace() &&
      FD->getName() == "addressof" && !isa<CXXMethodDecl>(FD) &&
      FD->getNumParams() == 1 && Call.getNumArgs() == 1 &&
      Call.isInstantiationDependent() && systemHeader(AST)) {
    auto Param = FD->getParamDecl(0)->getType();
    if (Param->isRValueReferenceType() &&
        Param->getPointeeType().isConstQualified())
      return false;
  }
  if (Call.getNumArgs() != 1 || FD->getNumParams() != 1 ||
      !FD->getParamDecl(0)->getType()->isRValueReferenceType() ||
      !FD->getIdentifier() || FD->getName() != "forward" ||
      !FD->isInStdNamespace() || isa<CXXMethodDecl>(FD))
    return true;
  const auto *Arg = Call.getArg(0)->IgnoreParenImpCasts();
  const auto *Lookup =
      dyn_cast<UnresolvedLookupExpr>(Call.getCallee()->IgnoreParenImpCasts());
  if (!Lookup || Lookup->getNumTemplateArgs() != 1)
    return true;
  // forward<U>(t) can bind a temporary produced by converting T to U.
  const auto &A = Lookup->template_arguments().front().getArgument();
  if (A.getKind() != TemplateArgument::Type)
    return true;
  auto T = A.getAsType();
  if (!isa<DeclRefExpr, MemberExpr>(Arg))
    return !forwardsMemberLValue(Arg, T, AST);
  if (!Arg->isLValue())
    return true;
  if (AST.getASTContext().hasSameUnqualifiedType(T.getNonReferenceType(),
                                                 Arg->getType()))
    return false;
  if (auto *DT = T->getAs<DecltypeType>())
    if (auto *Ref = dyn_cast<DeclRefExpr>(Arg))
      if (auto *From = dyn_cast<DeclRefExpr>(
              DT->getUnderlyingExpr()->IgnoreParenImpCasts()))
        return From->getDecl() != Ref->getDecl();
  return !forwardsTuplePack(N, Arg, T, AST);
}

// Deduction can leave a member expression with <dependent type> even
// though its object is a field of a known template. Propagate cv through
// non-mutable object fields only. A reference field never inherits const.
static std::optional<bool>
objectConst(const Expr *E, bool Arrow, const SelectionTree::Node *N,
            ParsedAST &AST, unsigned Depth = 0) {
  if (Depth > 8)
    return std::nullopt;
  if (!E) {
    for (; N; N = N->Parent)
      if (auto *F = N->ASTNode.get<FunctionDecl>()) {
        auto *M = dyn_cast<CXXMethodDecl>(F);
        if (M && M->isImplicitObjectMemberFunction() && !M->isVolatile())
          return M->isConst();
        break;
      }
    return std::nullopt;
  }
  E = E->IgnoreParenImpCasts();
  QualType T = E->getType();
  if (Arrow) {
    if (!T->isPointerType())
      return std::nullopt;
    T = T->getPointeeType();
  }
  if (T.isVolatileQualified())
    return std::nullopt;
  if (T.isConstQualified())
    return true;
  if (!T->isDependentType() || objectTemplate(T))
    return false;
  if (Arrow)
    return std::nullopt;
  if (auto *DR = dyn_cast<DeclRefExpr>(E)) {
    if (auto *V = dyn_cast<VarDecl>(DR->getDecl())) {
      auto Written = V->getType().getNonReferenceType();
      if (Written.isConstQualified())
        return true;
      if (auto Default = defaultedIdentityObject(Written, AST.getASTContext());
          !Default.isNull())
        return Default.isConstQualified();
      if (Written->getContainedAutoType() && V->hasInit()) {
        if (!V->getType()->isReferenceType())
          return false;
        return objectConst(V->getInit(), false, N, AST, Depth + 1);
      }
    }
  }
  if (auto *M = dyn_cast<CXXDependentScopeMemberExpr>(E)) {
    auto Decls = AST.getHeuristicResolver()->resolveMemberExpr(M);
    if (Decls.size() == 1)
      if (auto *Field = dyn_cast<FieldDecl>(Decls.front())) {
        auto FT = Field->getType();
        if (FT.getNonReferenceType().isConstQualified())
          return true;
        if (FT->isReferenceType() || Field->isMutable())
          return std::nullopt;
        return objectConst(M->isImplicitAccess() ? nullptr : M->getBase(),
                           M->isArrow(), N, AST, Depth + 1);
      }
  }
  // A concrete default container supplies the implicit object for a
  // member like c.begin(). Preserve a const enclosing object as well.
  if (auto *M = dyn_cast<MemberExpr>(E))
    if (auto *F = dyn_cast<FieldDecl>(M->getMemberDecl());
        F && !F->isMutable() && !F->getType()->isReferenceType())
      if (auto *P = F->getType()->getAs<TemplateTypeParmType>();
          P && P->getDecl() && P->getDecl()->hasDefaultArgument())
        return objectConst(M->getBase(), M->isArrow(), N, AST, Depth + 1);
  if (auto *Sub = dyn_cast<ArraySubscriptExpr>(E)) {
    auto *Resolver = AST.getHeuristicResolver();
    auto *RD = dyn_cast_or_null<CXXRecordDecl>(
        Resolver->resolveTypeToTagDecl(Sub->getLHS()->getType()));
    if (RD && (RD = RD->getDefinition())) {
      auto Name = AST.getASTContext().DeclarationNames.getCXXOperatorName(
          OO_Subscript);
      auto Ops = RD->lookup(Name);
      if (Ops.isSingleResult())
        if (auto *M = dyn_cast<CXXMethodDecl>(*Ops.begin());
            M && M->getReturnType()->isLValueReferenceType())
          return M->getReturnType().getNonReferenceType().isConstQualified();
    }
  }
  if (auto R = implicitAccessorResult(E, N, AST.getASTContext()); !R.isNull())
    return R.isConstQualified();
  return std::nullopt;
}

// Rank only the implicit object conversion. Different parameter lists,
// constraints and different specializations require full overload resolution.
static const CXXMethodDecl *
inferiorAccessor(const NamedDecl *First, const NamedDecl *Second,
                 const SelectionTree::Node *N, const CallExpr &Call,
                 ParsedAST &AST) {
  auto *A = dyn_cast<CXXMethodDecl>(First);
  auto *B = dyn_cast<CXXMethodDecl>(Second);
  auto Simple = [&](const CXXMethodDecl *M) {
    return M && M->isImplicitObjectMemberFunction() && !M->isVolatile() &&
           !M->isVariadic() && M->getNumParams() == Call.getNumArgs() &&
           !M->isDeleted() && !M->getDescribedFunctionTemplate() &&
           !M->getTrailingRequiresClause();
  };
  if (!Simple(A) || !Simple(B) || A->getParent() != B->getParent() ||
      A->getDeclName() != B->getDeclName() || A->isConst() == B->isConst())
    return nullptr;
  for (unsigned I = 0; I != A->getNumParams(); ++I)
    if (!AST.getASTContext().hasSameType(A->getParamDecl(I)->getType(),
                                         B->getParamDecl(I)->getType()))
      return nullptr;
  const Expr *Callee = Call.getCallee()->IgnoreParenImpCasts();
  const Expr *Base = nullptr;
  bool Arrow = false;
  if (auto *M = dyn_cast<CXXDependentScopeMemberExpr>(Callee)) {
    if (!M->isImplicitAccess()) {
      Base = M->getBase();
      Arrow = M->isArrow();
    }
  } else if (auto *U = dyn_cast<UnresolvedMemberExpr>(Callee)) {
    if (!U->isImplicitAccess()) {
      Base = U->getBase();
      Arrow = U->isArrow();
    }
  } else if (!isa<DependentScopeDeclRefExpr>(Callee))
    return nullptr;
  if (A->getRefQualifier() != RQ_None || B->getRefQualifier() != RQ_None) {
    if (Base && Base->isLValue() && !Arrow &&
        (A->getRefQualifier() == RQ_RValue) !=
            (B->getRefQualifier() == RQ_RValue))
      return A->getRefQualifier() == RQ_RValue ? A : B;
    return nullptr;
  }
  auto Const = objectConst(Base, Arrow, N, AST);
  if (!Const)
    return nullptr;
  return A->isConst() == *Const ? B : A;
}

// Decls are more complicated.
// The AST contains at least a declaration, maybe a definition.
// These are up-to-date, and so generally preferred over index results.
// We perform a single batch index lookup to find additional definitions.
std::vector<LocatedSymbol>
locateASTReferent(SourceLocation CurLoc, const syntax::Token *TouchedIdentifier,
                  ParsedAST &AST, llvm::StringRef MainFilePath,
                  const SymbolIndex *Index, ASTNodeKind &NodeKind) {
  const SourceManager &SM = AST.getSourceManager();
  // Results follow the order of Symbols.Decls.
  std::vector<LocatedSymbol> Result;

  static constexpr trace::Metric LocateASTReferentMetric(
      "locate_ast_referent", trace::Metric::Counter, "case");
  llvm::SmallVector<StringRef, 2> MismatchedAliasNames;
  auto AddResultDecl = [&](const NamedDecl *D) {
    // An unknown type may be recovered as the enclosing invalid variable.
    // The variable's own name remains a valid navigation site.
    if (TouchedIdentifier && isa<VarDecl>(D) && D->isInvalidDecl() &&
        D->getIdentifier() && D->getName() != TouchedIdentifier->text(SM) &&
        SM.isWrittenInSameFile(TouchedIdentifier->location(), D->getLocation()) &&
        SM.isBeforeInTranslationUnit(TouchedIdentifier->location(), D->getLocation()))
      return;
    // Clang can resolve a dependent qualified member call to the qualifier
    // alias itself. Keep the real member added by the augmentation below, but
    // do not emit that alias as a definition of the member name.
    if (TouchedIdentifier) {
      StringRef DeclName;
      if (auto *TD = dyn_cast<TypedefNameDecl>(D))
        DeclName = TD->getName();
      else if (auto *TD = dyn_cast<TagDecl>(D))
        DeclName = TD->getName();
      else if (auto *CT = dyn_cast<ClassTemplateDecl>(D))
        DeclName = CT->getName();
      if (!DeclName.empty() && DeclName != TouchedIdentifier->text(SM))
        MismatchedAliasNames.push_back(DeclName);
    }
    D = getPreferredDecl(D);
    auto Loc =
        makeLocation(AST.getASTContext(), nameLocation(*D, SM), MainFilePath);
    if (!Loc)
      return;

    Result.emplace_back();
    Result.back().Name = printName(AST.getASTContext(), *D);
    Result.back().PreferredDeclaration = *Loc;
    Result.back().ID = getSymbolID(D);
    if (const NamedDecl *Def = getDefinition(D))
      Result.back().Definition = makeLocation(
          AST.getASTContext(), nameLocation(*Def, SM), MainFilePath);
  };

  // Special case: if the cursor lands directly on a call expression (i.e.
  // its enclosing SelectionTree node is the CallExpr itself, not the callee
  // identifier or an argument), and the call invokes a forwarding wrapper
  // such as `std::make_unique<T>(...)`, navigate to the constructor of `T`
  // that the wrapper ultimately calls. This mirrors the existing
  // constructor-call behaviour: `Abc^()` jumps to the constructor while
  // `A^bc()` jumps to the type. The hook does not fire when the cursor is
  // on the wrapper's identifier; that path continues to navigate to the
  // wrapper itself via the candidate loop below.
  if (const auto *CE = findEnclosingCallAt(AST, CurLoc)) {
    if (const auto *Callee = CE->getDirectCallee()) {
      llvm::SmallPtrSet<const CXXConstructorDecl *, 1> Seen;
      for (const auto *Ctor :
           getForwardedConstructors(Callee, AST.ForwardingToConstructorCache))
        if (Seen.insert(Ctor).second) {
          LocateASTReferentMetric.record(1, "forwarded-constructor");
          AddResultDecl(Ctor);
        }
    }
  }
  if (!Result.empty()) {
    enhanceLocatedSymbolsFromIndex(Result, Index, MainFilePath);
    return Result;
  }

  // Emit all symbol locations (declaration or definition) from AST.
  DeclRelationSet Relations =
      DeclRelation::TemplatePattern | DeclRelation::Alias;
  auto Candidates =
      getDeclAtPositionWithRelations(AST, CurLoc, Relations, &NodeKind);
  // Only filter the selected callee, never arguments, address-of, or a call
  // already resolved by Sema. Overloads may come from different
  // specializations.
  if (Candidates.size() != 1 && TouchedIdentifier) {
    unsigned Begin = SM.getFileOffset(TouchedIdentifier->location());
    auto Tree =
        SelectionTree::createRight(AST.getASTContext(), AST.getTokens(), Begin,
                                   Begin + TouchedIdentifier->length());
    auto *N = Tree.commonAncestor();
    auto *E = N ? N->ASTNode.get<Expr>() : nullptr;
    auto *Call = N && N->Parent ? N->Parent->ASTNode.get<CallExpr>() : nullptr;
    // A using declaration and the method it imports can both be in
    // the lookup set. Sema has already resolved direct member calls.
    if (Call && E && Call->getCallee()->IgnoreParenImpCasts() == E &&
        isa<MemberExpr>(E) && Call->getDirectCallee() &&
        Candidates.size() > 1 && AST.getLangOpts().MSVCCompat &&
        systemHeader(AST) && llvm::any_of(Candidates, [](const auto &C) {
          return isa<CXXMethodDecl>(C.first);
        }))
      llvm::erase_if(Candidates, [](const auto &C) {
        return isa<UsingDecl, UsingShadowDecl, UnresolvedUsingValueDecl>(C.first);
      });
    if (Call && E && Call->getCallee()->IgnoreParenImpCasts() == E &&
        isa<OverloadExpr, CXXDependentScopeMemberExpr,
            DependentScopeDeclRefExpr>(E)) {
      if (systemHeader(AST))
        if (const auto *Friend = exactHiddenFriend(*Call, AST.getASTContext())) {
          AddResultDecl(Friend);
          return Result;
        }
      // A dependent return type or a non-deduced self parameter can
      // leave ordinary lookup empty. Recover only an actual cv overload
      // pair from the written receiver, before the index falls back to names.
      if (Candidates.empty())
        if (auto *M = dyn_cast<CXXDependentScopeMemberExpr>(E);
            M && !M->isImplicitAccess() && !M->isArrow() &&
            M->getMemberLoc() == TouchedIdentifier->location()) {
          auto &Ctx = AST.getASTContext();
          auto Object = implicitAccessorResult(M->getBase(), N, Ctx);
          if (Object.isNull())
            Object = defaultedIdentityObject(M->getBase()->getType(), Ctx);
          if (!Object.isNull())
            if (auto *RD = dyn_cast_or_null<CXXRecordDecl>(
                    AST.getHeuristicResolver()->resolveTypeToTagDecl(Object));
                RD && (RD = RD->getDefinition())) {
              auto Found = RD->lookup(M->getMember());
              if (std::distance(Found.begin(), Found.end()) == 2) {
                auto I = Found.begin();
                auto *A = *I;
                auto *B = *++I;
                if (auto *Drop = inferiorAccessor(A, B, N, *Call, AST))
                  Candidates.emplace_back(A == Drop ? B : A, DeclRelationSet{});
              }
            }
        }
      // A dependent field may hold one of several different record types.
      // Resolve the member within each branch before using any name index.
      if (auto *M = dyn_cast<CXXDependentScopeMemberExpr>(E);
          M && Candidates.empty() && !M->isImplicitAccess() && !M->isArrow() &&
          systemHeader(AST)) {
        auto *Resolver = AST.getHeuristicResolver();
        conditionalBranches(
            Resolver->resolveExprToType(M->getBase()), [&](QualType Branch) {
              auto *RD = dyn_cast_or_null<CXXRecordDecl>(
                  Resolver->resolveTypeToTagDecl(Branch));
              if (RD && (RD = RD->getDefinition()))
                for (auto *D : RD->lookup(M->getMember()))
                  if (D->getAsFunction() && !D->isInvalidDecl() &&
                      !D->isImplicit())
                    Candidates.emplace_back(D, DeclRelationSet{});
            });
      }
      // Even in a dependent formatter<C<T>, CharT>, the outer template C
      // is fixed. A formatter for a pointer, scalar or another string family
      // cannot provide a competing member. Keep every matching overload.
      if (auto *M = dyn_cast<CXXDependentScopeMemberExpr>(E);
          M && !M->isImplicitAccess() && !M->isArrow() && systemHeader(AST) &&
          Candidates.size() > 1) {
        auto Type = M->getBase()->getType().getNonReferenceType();
        auto *CT = objectTemplate(Type);
        auto *Spec = Type->getAs<TemplateSpecializationType>();
        if (CT && CT->isInStdNamespace() && CT->getIdentifier() &&
            CT->getName() == "formatter" && Spec &&
            !Spec->template_arguments().empty() &&
            Spec->template_arguments().front().getKind() ==
                TemplateArgument::Type)
          if (auto *Family = objectTemplate(
                  Spec->template_arguments().front().getAsType())) {
            auto Matches = [&](const auto &C) {
              auto *Part = dyn_cast<ClassTemplatePartialSpecializationDecl>(
                  C.first->getDeclContext());
              if (!Part ||
                  Part->getSpecializedTemplate()->getCanonicalDecl() !=
                      CT->getCanonicalDecl() ||
                  Part->getTemplateArgs()[0].getKind() !=
                      TemplateArgument::Type)
                return false;
              auto *Other =
                  objectTemplate(Part->getTemplateArgs()[0].getAsType());
              return Other &&
                     Other->getCanonicalDecl() == Family->getCanonicalDecl();
            };
            if (llvm::any_of(Candidates, Matches))
              llvm::erase_if(Candidates,
                             [&](const auto &C) { return !Matches(C); });
          }
      }
      llvm::erase_if(Candidates, [&](const auto &Item) {
        return !possibleCallee(*Item.first, *Call, N, AST);
      });
      // An SDK wrapper macro can use one argument as both the name of
      // the generated template and the callee in its body. When that
      // call is ill-formed, offer the unique underlying C declaration
      // from Clang's lookup set, never the wrapper or another overload.
      if (Candidates.empty() && AST.getLangOpts().MSVCCompat &&
          systemHeader(AST))
        if (auto *L = dyn_cast<UnresolvedLookupExpr>(E);
            L && SM.isMacroArgExpansion(L->getNameLoc()) &&
            SM.getSpellingLoc(L->getNameLoc()) == TouchedIdentifier->location()) {
          const FunctionDecl *API = nullptr;
          for (auto *D : L->decls()) {
            auto *F = dyn_cast<FunctionDecl>(D->getUnderlyingDecl());
            if (!F || F->isInvalidDecl() || !F->isExternC() ||
                F->getLocation().isMacroID() || F->getDescribedFunctionTemplate())
              continue;
            if (API && API->getCanonicalDecl() != F->getCanonicalDecl()) {
              API = nullptr;
              break;
            }
            API = F;
          }
          if (API)
            Candidates.emplace_back(API, DeclRelationSet{});
        }
      if (Candidates.size() > 1) {
        if (systemHeader(AST))
          if (auto *Generic = qualifiedSwap(AST, *Call, Candidates))
            Candidates.assign(1, {Generic, DeclRelationSet{}});
        narrowIndexedGet(*Call, Candidates);
      }
      if (Candidates.size() == 2)
        if (auto *Drop = inferiorAccessor(Candidates[0].first,
                                          Candidates[1].first, N, *Call, AST))
          llvm::erase_if(Candidates,
                         [&](const auto &C) { return C.first == Drop; });
    }
  }
  llvm::DenseSet<SymbolID> VirtualMethods;
  for (const auto &E : Candidates) {
    const NamedDecl *D = E.first;
    // An in-class constructor with no separate definition has no toggle
    // target. Its declaring record is the source of its injected class name.
    if (const auto *Ctor = dyn_cast<CXXConstructorDecl>(D))
      if (TouchedIdentifier &&
          Ctor->getLocation() == TouchedIdentifier->location() &&
          !Ctor->isOutOfLine() && Ctor->getCanonicalDecl() == Ctor &&
          Ctor->getDefinition() == Ctor && !Ctor->isImplicit()) {
        AddResultDecl(Ctor->getParent());
        continue;
      }
    if (const auto *CMD = llvm::dyn_cast<CXXMethodDecl>(D)) {
      // Special case: virtual void ^method() = 0: jump to all overrides.
      // FIXME: extend it to ^virtual, unfortunately, virtual location is not
      // saved in the AST.
      if (CMD->isPureVirtual()) {
        if (TouchedIdentifier && SM.getSpellingLoc(CMD->getLocation()) ==
                                     TouchedIdentifier->location()) {
          VirtualMethods.insert(getSymbolID(CMD));
          LocateASTReferentMetric.record(1, "method-to-override");
        }
      }
      // Special case: void foo() ^override: jump to the overridden method.
      if (NodeKind.isSame(ASTNodeKind::getFromNodeKind<OverrideAttr>()) ||
          NodeKind.isSame(ASTNodeKind::getFromNodeKind<FinalAttr>())) {
        // We may be overridding multiple methods - offer them all.
        for (const NamedDecl *ND : CMD->overridden_methods())
          AddResultDecl(ND);
        continue;
      }
    }
    // Special case: - (void)^method {} should jump to overrides, but the decl
    // shouldn't, only the definition. Note that an Objective-C method can
    // override a parent class or protocol.
    //
    // FIXME: Support jumping from a protocol decl to overrides on go-to
    // definition.
    if (const auto *OMD = llvm::dyn_cast<ObjCMethodDecl>(D)) {
      if (OMD->isThisDeclarationADefinition() && TouchedIdentifier &&
          objcMethodIsTouched(SM, OMD, TouchedIdentifier->location())) {
        llvm::SmallVector<const ObjCMethodDecl *, 4> Overrides;
        OMD->getOverriddenMethods(Overrides);
        if (!Overrides.empty()) {
          for (const auto *Override : Overrides)
            AddResultDecl(Override);
          LocateASTReferentMetric.record(1, "objc-overriden-method");
        }
        AddResultDecl(OMD);
        continue;
      }
    }

    // Special case: the cursor is on an alias, prefer other results.
    // This targets "using ns::^Foo", where the target is more interesting.
    // This does not trigger on renaming aliases:
    //   `using Foo = ^Bar` already targets Bar via a TypeLoc
    //   `using ^Foo = Bar` has no other results, as Underlying is filtered.
    if (E.second & DeclRelation::Alias && Candidates.size() > 1 &&
        // beginLoc/endLoc are a token range, so rewind the identifier we're in.
        SM.isPointWithin(TouchedIdentifier ? TouchedIdentifier->location()
                                           : CurLoc,
                         D->getBeginLoc(), D->getEndLoc()))
      continue;

    // Special case: the point of declaration of a template specialization,
    // it's more useful to navigate to the template declaration.
    if (auto *CTSD = dyn_cast<ClassTemplateSpecializationDecl>(D)) {
      if (TouchedIdentifier &&
          D->getLocation() == TouchedIdentifier->location()) {
        LocateASTReferentMetric.record(1, "template-specialization-to-primary");
        AddResultDecl(CTSD->getSpecializedTemplate());
        continue;
      }
    }

    // Special case: if the class name is selected, also map Objective-C
    // categories and category implementations back to their class interface.
    //
    // Since `TouchedIdentifier` might refer to the `ObjCCategoryImplDecl`
    // instead of the `ObjCCategoryDecl` we intentionally check the contents
    // of the locs when checking for class name equivalence.
    if (const auto *CD = dyn_cast<ObjCCategoryDecl>(D))
      if (const auto *ID = CD->getClassInterface())
        if (TouchedIdentifier &&
            (CD->getLocation() == TouchedIdentifier->location() ||
             ID->getName() == TouchedIdentifier->text(SM))) {
          LocateASTReferentMetric.record(1, "objc-category-to-class");
          AddResultDecl(ID);
        }

    LocateASTReferentMetric.record(1, "regular");
    // Otherwise the target declaration is the right one.
    AddResultDecl(D);
  }
  // An unqualified member access in a class template may reach a dependent
  // base. Heuristic lookup resolves the primary base template, while a partial
  // specialization of that base can provide a different member for another
  // valid instantiation (e.g. span's dynamic_extent storage). Keep every
  // explicit AST result and add members declared by the base template's
  // specializations; never replace the resolved primary candidates.
  if (TouchedIdentifier && systemHeader(AST) &&
      AST.getLangOpts().CPlusPlus && !Result.empty()) {
    auto Begin = SM.getFileOffset(TouchedIdentifier->location());
    auto Tree = SelectionTree::createRight(
        AST.getASTContext(), AST.getTokens(), Begin,
        Begin + TouchedIdentifier->length());
    auto *Node = Tree.commonAncestor();
    auto *DepMember =
        Node ? Node->ASTNode.get<CXXDependentScopeMemberExpr>() : nullptr;
    auto *Member = Node ? Node->ASTNode.get<UnresolvedMemberExpr>() : nullptr;
    bool ImplicitAccess = false;
    DeclarationName MemberName;
    SourceLocation MemberLoc;
    if (DepMember) {
      ImplicitAccess = DepMember->isImplicitAccess();
      MemberName = DepMember->getMember();
      MemberLoc = DepMember->getMemberLoc();
    } else if (Member) {
      ImplicitAccess = Member->isImplicitAccess();
      MemberName = Member->getMemberName();
      MemberLoc = Member->getMemberLoc();
    }
    const CXXRecordDecl *EnclosingRecord = nullptr;
    for (auto *P = Node; P && !EnclosingRecord; P = P->Parent)
      if (auto *RD = P->ASTNode.get<CXXRecordDecl>())
        if (RD->getDescribedClassTemplate() ||
            isa<ClassTemplatePartialSpecializationDecl>(RD))
          EnclosingRecord = RD;
    const CXXRecordDecl *EnclosingDef =
        EnclosingRecord ? (EnclosingRecord->getDefinition()
                               ? EnclosingRecord->getDefinition()
                               : EnclosingRecord)
                        : nullptr;
    // A member declared in the enclosing class hides same-named base members
    // unless the class explicitly imports them with a using-declaration.
    // Do not re-add hidden base overloads for an unqualified dependent call.
    bool EnclosingHidesBase = false;
    if (EnclosingDef && MemberName.isIdentifier()) {
      auto Own = EnclosingDef->lookup(MemberName);
      bool HasUsing = llvm::any_of(Own, [](const NamedDecl *D) {
        return isa<UsingShadowDecl, UsingDecl, UnresolvedUsingValueDecl>(D);
      });
      bool HasOwnMethod = llvm::any_of(Own, [](const NamedDecl *D) {
        return isa<CXXMethodDecl>(D);
      });
      EnclosingHidesBase = HasOwnMethod && !HasUsing;
    }
    if ((DepMember || Member) && ImplicitAccess && EnclosingRecord &&
        !EnclosingHidesBase && MemberLoc == TouchedIdentifier->location() &&
        MemberName.isIdentifier()) {
      auto *Ctx = &AST.getASTContext();
      llvm::SmallVector<const NamedDecl *, 8> ExtraMembers;
      llvm::SmallPtrSet<const CXXRecordDecl *, 8> VisitedRecords;
      llvm::SmallPtrSet<const ClassTemplateDecl *, 8> VisitedTemplates;
      auto AddMembers = [&](const CXXRecordDecl *Record) {
        if (!Record)
          return;
        if (const auto *Def = Record->getDefinition())
          Record = Def;
        for (auto *D : Record->lookup(MemberName))
          if (D && !D->isImplicit() && !D->isInvalidDecl())
            ExtraMembers.push_back(D);
      };
      auto VisitBases = [&](auto &&Self, const CXXRecordDecl *Record) -> void {
        if (!Record || !VisitedRecords.insert(Record).second)
          return;
        if (const auto *Def = Record->getDefinition())
          Record = Def;
        for (const auto &Base : Record->bases()) {
          const auto *Spec =
              Base.getType()->getAs<TemplateSpecializationType>();
          if (!Spec)
            continue;
          const auto *CT = dyn_cast_or_null<ClassTemplateDecl>(
              Spec->getTemplateName().getAsTemplateDecl());
          if (!CT || !VisitedTemplates.insert(CT->getCanonicalDecl()).second)
            continue;
          AddMembers(CT->getTemplatedDecl());
          llvm::SmallVector<ClassTemplatePartialSpecializationDecl *, 4>
              Partial;
          CT->getPartialSpecializations(Partial);
          for (auto *Part : Partial)
            AddMembers(Part);
          for (auto *Explicit : CT->specializations()) {
            if (Explicit->getSpecializationKind() == TSK_ExplicitSpecialization &&
                Explicit->isThisDeclarationADefinition())
              AddMembers(Explicit);
          }
        }
      };
      VisitBases(VisitBases, EnclosingRecord);
      for (auto *D : ExtraMembers) {
        const NamedDecl *Preferred = getPreferredDecl(D);
        auto Loc = makeLocation(*Ctx, nameLocation(*Preferred, SM), MainFilePath);
        if (!Loc || llvm::any_of(Result, [&](const LocatedSymbol &S) {
              return S.PreferredDeclaration == *Loc;
            }))
          continue;
        AddResultDecl(D);
      }
    }
  }
  // A member call on a dependent specialization of a class template can
  // resolve to the primary template while another valid partial
  // specialization declares the same member (for example a guard's _Dismiss).
  if (TouchedIdentifier && systemHeader(AST) &&
      AST.getLangOpts().CPlusPlus) {
    auto Begin = SM.getFileOffset(TouchedIdentifier->location());
    auto Tree = SelectionTree::createRight(
        AST.getASTContext(), AST.getTokens(), Begin,
        Begin + TouchedIdentifier->length());
    auto *Node = Tree.commonAncestor();
    const Expr *Receiver = nullptr;
    DeclarationName MemberName;
    bool SameLoc = false;
    if (auto *M = Node ? Node->ASTNode.get<MemberExpr>() : nullptr) {
      // An unqualified reference to a member of the current instantiation
      // cannot select a sibling specialization's implementation.
      if (!M->isImplicitAccess())
        Receiver = M->getBase();
      MemberName = M->getMemberDecl()->getDeclName();
      SameLoc = M->getMemberLoc() == TouchedIdentifier->location();
    } else if (auto *M = Node
                            ? Node->ASTNode.get<CXXDependentScopeMemberExpr>()
                            : nullptr) {
      if (!M->isImplicitAccess())
        Receiver = M->getBase();
      MemberName = M->getMember();
      SameLoc = M->getMemberLoc() == TouchedIdentifier->location();
    } else if (auto *M = Node ? Node->ASTNode.get<UnresolvedMemberExpr>()
                             : nullptr) {
      if (!M->isImplicitAccess())
        Receiver = M->getBase();
      MemberName = M->getMemberName();
      SameLoc = M->getMemberLoc() == TouchedIdentifier->location();
    }
    if (Receiver && SameLoc && MemberName.isIdentifier()) {
      QualType T = Receiver->getType().getNonReferenceType();
      if (T->isPointerType())
        T = T->getPointeeType();
      const bool ReceiverConst = T.isConstQualified();
      auto *Spec = T->getAs<TemplateSpecializationType>();
      ClassTemplateDecl *CT = nullptr;
      if (Spec && !Spec->isTypeAlias())
        CT = dyn_cast_or_null<ClassTemplateDecl>(
            Spec->getTemplateName().getAsTemplateDecl());
      if (!CT && T->isDependentType())
        if (auto *RD = dyn_cast_or_null<CXXRecordDecl>(
                AST.getHeuristicResolver()->resolveTypeToTagDecl(T))) {
          if (auto *Own = RD->getDescribedClassTemplate())
            CT = Own;
          else if (auto *Part =
                       dyn_cast<ClassTemplatePartialSpecializationDecl>(RD))
            CT = Part->getSpecializedTemplate();
          else if (auto *Inst = dyn_cast<ClassTemplateSpecializationDecl>(RD))
            CT = Inst->getSpecializedTemplate();
        }
      // In the body of a class template, the injected class name refers to
      // this specialization. Another specialization cannot contribute a
      // member to a receiver of that very type.
      if (CT && T->isDependentType()) {
          const auto *Injected = T->getAs<InjectedClassNameType>();
          llvm::SmallVector<const NamedDecl *, 8> ExtraMembers;
          const auto *Call = Node->Parent
                                 ? Node->Parent->ASTNode.get<CallExpr>()
                                 : nullptr;
          if (Call && Call->getCallee()->IgnoreParenImpCasts() !=
                          Node->ASTNode.get<Expr>())
            Call = nullptr;
          auto Represented = [&](const CXXRecordDecl *RD) {
            return llvm::any_of(Candidates, [&](const auto &Item) {
              auto *Owner = dyn_cast<CXXRecordDecl>(Item.first->getDeclContext());
              return Owner && Owner->getCanonicalDecl() == RD->getCanonicalDecl();
            });
          };
          auto AddFrom = [&](const CXXRecordDecl *RD) {
            if (!RD)
              return;
            // Do not add a partial specialization whose first argument is
            // structurally incompatible with the written receiver.
            if (auto *S = dyn_cast<ClassTemplateSpecializationDecl>(RD);
                S && Spec && !Spec->template_arguments().empty() &&
                S->getTemplateArgs().size()) {
              auto &Actual = Spec->template_arguments().front();
              auto &Pattern = S->getTemplateArgs()[0];
              if (Actual.getKind() == TemplateArgument::Type &&
                  Pattern.getKind() == TemplateArgument::Type) {
                QualType A = Actual.getAsType(), P = Pattern.getAsType();
                auto *AC = objectTemplate(A), *PC = objectTemplate(P);
                if ((AC && PC &&
                     AC->getCanonicalDecl() != PC->getCanonicalDecl()) ||
                    (AC && (P->isBuiltinType() || P->isPointerType() ||
                            P->isArrayType())))
                  return;
              }
            }
            const auto *Def = RD->getDefinition();
            if (!Def)
              return;
            RD = Def;
            // Another overload in a record already selected by Clang must not
            // be added: const, ref-qualified and arity selection already chose
            // the viable member from that class.
            if (Represented(RD))
              return;
            for (auto *D : RD->lookup(MemberName)) {
              if (!D || D->isImplicit() || D->isInvalidDecl() ||
                  llvm::is_contained(ExtraMembers, D))
                continue;
              if (auto *MD = dyn_cast<CXXMethodDecl>(D))
                if (!MD->isStatic() && MD->isConst() != ReceiverConst)
                  continue;
              if (!Call || possibleCallee(*D, *Call, Node, AST))
                ExtraMembers.push_back(D);
            }
          };
          llvm::SmallVector<ClassTemplatePartialSpecializationDecl *, 4>
              Parts;
          if (!Injected) {
            CT->getPartialSpecializations(Parts);
            for (auto *Part : Parts)
              AddFrom(Part->getDefinition() ? Part->getDefinition() : Part);
            for (auto *Explicit : CT->specializations())
              if (Explicit->getSpecializationKind() ==
                      TSK_ExplicitSpecialization &&
                  Explicit->isThisDeclarationADefinition())
                AddFrom(Explicit);
          }
          // Data members inherited from a dependent base template can be
          // static in one partial specialization and non-static in another.
          // Only fields/static data are copied from the one-level base
          // closure; non-static member functions need const/ref viability
          // filtering and must not be added wholesale here.
          auto AddBaseFields = [&](const CXXRecordDecl *RD) {
            if (!RD)
              return;
            const auto *Def = RD->getDefinition();
            if (!Def)
              return;
            for (const auto &Base : Def->bases()) {
              QualType BT = Base.getType().getNonReferenceType();
              if (BT.isNull())
                continue;
              auto *BSpec = BT->getAs<TemplateSpecializationType>();
              if (!BSpec || BSpec->isTypeAlias())
                continue;
              auto *BCT = dyn_cast_or_null<ClassTemplateDecl>(
                  BSpec->getTemplateName().getAsTemplateDecl());
              if (!BCT)
                continue;
              auto AddData = [&](const CXXRecordDecl *BRD) {
                if (!BRD)
                  return;
                const auto *BDef = BRD->getDefinition();
                if (!BDef)
                  return;
                BRD = BDef;
                if (Represented(BRD))
                  return;
                for (auto *D : BRD->lookup(MemberName)) {
                  auto *VD = dyn_cast<VarDecl>(D);
                  if (!VD || (!isa<FieldDecl>(VD) && !VD->isStaticDataMember()))
                    continue;
                  if (!D->isImplicit() && !D->isInvalidDecl() &&
                      !llvm::is_contained(ExtraMembers, D))
                    ExtraMembers.push_back(D);
                }
              };
              AddData(BCT->getTemplatedDecl());
              llvm::SmallVector<ClassTemplatePartialSpecializationDecl *, 4>
                  BParts;
              BCT->getPartialSpecializations(BParts);
              for (auto *BPart : BParts)
                AddData(BPart);
            }
          };
          if (Injected) {
            // Its own dependent bases can still vary when instantiated.
            auto *RD = Injected->getDecl()->getDefinition();
            if (RD && RD->lookup(MemberName).empty())
              AddBaseFields(RD);
          } else {
            AddBaseFields(CT->getTemplatedDecl());
            for (auto *Part : Parts)
              AddBaseFields(Part);
          }
          for (auto *D : ExtraMembers) {
            const NamedDecl *Preferred = getPreferredDecl(D);
            auto Loc = makeLocation(AST.getASTContext(),
                                    nameLocation(*Preferred, SM), MainFilePath);
            if (!Loc || llvm::any_of(Result, [&](const LocatedSymbol &S) {
                  return S.PreferredDeclaration == *Loc;
                }))
              continue;
            AddResultDecl(D);
          }
        }
      }
    }

  // A qualified static member of a class template can be inherited from a
  // base template whose partial specializations are not represented by the
  // primary lookup. Add members from the transitive base-template closure of
  // the written class-template-id.
  if (TouchedIdentifier && systemHeader(AST) &&
      AST.getLangOpts().CPlusPlus) {
    auto Begin = SM.getFileOffset(TouchedIdentifier->location());
    auto Tree = SelectionTree::createRight(
        AST.getASTContext(), AST.getTokens(), Begin,
        Begin + TouchedIdentifier->length());
    auto *Ref = Tree.commonAncestor()
                    ? Tree.commonAncestor()
                          ->ASTNode.get<DependentScopeDeclRefExpr>()
                    : nullptr;
    if (Ref && Ref->getLocation() == TouchedIdentifier->location() &&
        Ref->getDeclName().isIdentifier()) {
      auto Q = Ref->getQualifier();
      if (Q.getKind() == NestedNameSpecifier::Kind::Type) {
        QualType T(Q.getAsType(), 0);
        if (T->isPointerType())
          T = T->getPointeeType();
        auto *Spec = T->getAs<TemplateSpecializationType>();
        if (Spec && !Spec->isTypeAlias() && T->isDependentType()) {
          auto *CT = dyn_cast_or_null<ClassTemplateDecl>(
              Spec->getTemplateName().getAsTemplateDecl());
          if (CT) {
            DeclarationName MemberName = Ref->getDeclName();
            llvm::SmallPtrSet<const CXXRecordDecl *, 24> Visited;
            llvm::SmallVector<const NamedDecl *, 12> ExtraMembers;
            auto Represented = [&](const CXXRecordDecl *RD) {
              return llvm::any_of(Candidates, [&](const auto &Item) {
                auto *Owner =
                    dyn_cast<CXXRecordDecl>(Item.first->getDeclContext());
                return Owner &&
                       Owner->getCanonicalDecl() == RD->getCanonicalDecl();
              });
            };
            auto Visit = [&](auto &&Self, const CXXRecordDecl *RD) -> void {
              if (!RD)
                return;
              // Forward-declared primary templates have no DefinitionData;
              // never call bases()/lookup() on an undefined record.
              const auto *Def = RD->getDefinition();
              if (!Def)
                return;
              RD = Def;
              if (!Visited.insert(RD).second)
                return;
              if (!Represented(RD))
                for (auto *D : RD->lookup(MemberName)) {
                  if (!D || D->isImplicit() || D->isInvalidDecl() ||
                      llvm::is_contained(ExtraMembers, D))
                    continue;
                  // Only static members are independent of the object's
                  // cv/ref category. Non-static inherited overloads need the
                  // ordinary const/ref viability filter and must not be
                  // re-added here (for example const _Get_scary()).
                  bool IsStatic = false;
                  if (auto *MD = dyn_cast<CXXMethodDecl>(D)) {
                    IsStatic = MD->isStatic();
                  } else if (auto *FT = dyn_cast<FunctionTemplateDecl>(D)) {
                    if (auto *M =
                            dyn_cast<CXXMethodDecl>(FT->getTemplatedDecl()))
                      IsStatic = M->isStatic();
                  } else if (auto *VD = dyn_cast<VarDecl>(D)) {
                    // Static data members are VarDecl, not FieldDecl.
                    IsStatic = !isa<FieldDecl>(VD);
                  }
                  if (IsStatic)
                    ExtraMembers.push_back(D);
                }
              for (const auto &Base : RD->bases()) {
                QualType BT = Base.getType().getNonReferenceType();
                if (BT.isNull())
                  continue;
                auto *BSpec = BT->getAs<TemplateSpecializationType>();
                // A dependent conditional base can inherit the named static
                // operation from either branch, including nested conditionals.
                if (BSpec && BSpec->isTypeAlias())
                  conditionalBranches(BT, [&](QualType T) {
                    if (auto *BRD = T->getAsCXXRecordDecl())
                      Self(Self, BRD);
                  });
                if (BSpec && !BSpec->isTypeAlias()) {
                  auto *BCT = dyn_cast_or_null<ClassTemplateDecl>(
                      BSpec->getTemplateName().getAsTemplateDecl());
                  if (BCT) {
                    Self(Self, BCT->getTemplatedDecl());
                    llvm::SmallVector<
                        ClassTemplatePartialSpecializationDecl *, 4>
                        Parts;
                    BCT->getPartialSpecializations(Parts);
                    for (auto *Part : Parts)
                      Self(Self, Part);
                    for (auto *Explicit : BCT->specializations())
                      if (Explicit->getSpecializationKind() ==
                              TSK_ExplicitSpecialization &&
                          Explicit->isThisDeclarationADefinition())
                        Self(Self, Explicit);
                    continue;
                  }
                }
                if (auto *BRD = dyn_cast_or_null<CXXRecordDecl>(
                        AST.getHeuristicResolver()->resolveTypeToTagDecl(BT)))
                  Self(Self, BRD);
              }
            };
            Visit(Visit, CT->getTemplatedDecl());
            llvm::SmallVector<ClassTemplatePartialSpecializationDecl *, 4>
                Parts;
            CT->getPartialSpecializations(Parts);
            for (auto *Part : Parts)
              Visit(Visit, Part);
            for (auto *Explicit : CT->specializations())
              if (Explicit->getSpecializationKind() ==
                      TSK_ExplicitSpecialization &&
                  Explicit->isThisDeclarationADefinition())
                Visit(Visit, Explicit);
            for (auto *D : ExtraMembers) {
              const NamedDecl *Preferred = getPreferredDecl(D);
              auto Loc = makeLocation(AST.getASTContext(),
                                      nameLocation(*Preferred, SM), MainFilePath);
              if (!Loc || llvm::any_of(Result, [&](const LocatedSymbol &S) {
                    return S.PreferredDeclaration == *Loc;
                  }))
                continue;
              AddResultDecl(D);
            }
          }
        }
      }
    }
  }
  if (TouchedIdentifier && !MismatchedAliasNames.empty() &&
      llvm::any_of(Result, [&](const LocatedSymbol &S) {
        return S.Name == TouchedIdentifier->text(SM);
      }))
    llvm::erase_if(Result, [&](const LocatedSymbol &S) {
      return llvm::is_contained(MismatchedAliasNames, StringRef(S.Name));
    });
  // Constrained partial specializations may share an index key. An alias
  // in such a record is already its own definition, with no out-of-line
  // implementation for the index to supply.
  if (Candidates.size() == 1 && Result.size() == 1 &&
      isa<TypedefNameDecl>(Candidates.front().first) &&
      isa<ClassTemplatePartialSpecializationDecl>(
          Candidates.front().first->getDeclContext()))
    return Result;
  enhanceLocatedSymbolsFromIndex(Result, Index, MainFilePath);

  // The canonical namespace block can be in a distant header. Prefer
  // the nearest preceding block of the same namespace in this file.
  if (Result.size() == 1 && Candidates.size() == 1 && TouchedIdentifier &&
      AST.getLangOpts().MSVCCompat)
    if (auto *NS = dyn_cast<NamespaceDecl>(Candidates.front().first);
        NS && systemHeader(AST)) {
      const NamespaceDecl *Best = nullptr;
      for (auto *Block : NS->redecls()) {
        auto L = Block->getLocation();
        if (L.isInvalid() || !L.isFileID() || !SM.isWrittenInMainFile(L) ||
            !SM.isBeforeInTranslationUnit(L, TouchedIdentifier->location()))
          continue;
        if (!Best || SM.isBeforeInTranslationUnit(Best->getLocation(), L))
          Best = Block;
      }
      if (Best)
        if (auto L = makeLocation(AST.getASTContext(), Best->getLocation(),
                                  MainFilePath)) {
          auto &First = Result.front();
          // Keep the original namespace available when the local block
          // reopens one defined by another header.
          auto Canonical = First.Definition.value_or(First.PreferredDeclaration);
          First.PreferredDeclaration = *L;
          First.Definition = *L;
          if (Canonical.uri != L->uri)
            Result.push_back({First.Name, Canonical, Canonical, First.ID});
        }
    }

  auto Overrides = findImplementors(VirtualMethods, RelationKind::OverriddenBy,
                                    Index, MainFilePath);
  Result.insert(Result.end(), Overrides.begin(), Overrides.end());
  return Result;
}

std::vector<LocatedSymbol> locateSymbolForType(const ParsedAST &AST,
                                               const QualType &Type,
                                               const SymbolIndex *Index) {
  const auto &SM = AST.getSourceManager();
  auto MainFilePath = AST.tuPath();

  // FIXME: this sends unique_ptr<Foo> to unique_ptr<T>.
  // Likely it would be better to send it to Foo (heuristically) or to both.
  auto Decls = targetDecl(DynTypedNode::create(Type.getNonReferenceType()),
                          DeclRelation::TemplatePattern | DeclRelation::Alias,
                          AST.getHeuristicResolver());
  if (Decls.empty())
    return {};

  std::vector<LocatedSymbol> Results;
  const auto &ASTContext = AST.getASTContext();

  for (const NamedDecl *D : Decls) {
    D = getPreferredDecl(D);

    auto Loc = makeLocation(ASTContext, nameLocation(*D, SM), MainFilePath);
    if (!Loc)
      continue;

    Results.emplace_back();
    Results.back().Name = printName(ASTContext, *D);
    Results.back().PreferredDeclaration = *Loc;
    Results.back().ID = getSymbolID(D);
    if (const NamedDecl *Def = getDefinition(D))
      Results.back().Definition =
          makeLocation(ASTContext, nameLocation(*Def, SM), MainFilePath);
  }
  enhanceLocatedSymbolsFromIndex(Results, Index, MainFilePath);

  return Results;
}

bool tokenSpelledAt(SourceLocation SpellingLoc, const syntax::TokenBuffer &TB) {
  auto ExpandedTokens = TB.expandedTokens(
      TB.sourceManager().getMacroArgExpandedLocation(SpellingLoc));
  return !ExpandedTokens.empty();
}

llvm::StringRef sourcePrefix(SourceLocation Loc, const SourceManager &SM) {
  auto D = SM.getDecomposedLoc(Loc);
  bool Invalid = false;
  llvm::StringRef Buf = SM.getBufferData(D.first, &Invalid);
  if (Invalid || D.second > Buf.size())
    return "";
  return Buf.substr(0, D.second);
}

bool isDependentName(ASTNodeKind NodeKind) {
  return NodeKind.isSame(ASTNodeKind::getFromNodeKind<OverloadExpr>()) ||
         NodeKind.isSame(
             ASTNodeKind::getFromNodeKind<CXXDependentScopeMemberExpr>()) ||
         NodeKind.isSame(
             ASTNodeKind::getFromNodeKind<DependentScopeDeclRefExpr>());
}

// When the receiver itself is a template parameter (including a generic
// lambda's auto), a fuzzy index query can borrow members of unrelated
// records. Leave unresolved uses for the instantiation index.
bool needsConcreteReceiver(ParsedAST &AST, const syntax::Token &Tok) {
  unsigned Begin = AST.getSourceManager().getFileOffset(Tok.location());
  auto Sel = SelectionTree::createRight(AST.getASTContext(), AST.getTokens(),
                                       Begin, Begin + Tok.length());
  const auto *Node = Sel.commonAncestor();
  if (!Node)
    return false;
  if (const auto *Ref = Node->ASTNode.get<DependentScopeDeclRefExpr>()) {
    auto Q = Ref->getQualifier();
    return Ref->getLocation() == Tok.location() &&
           Q.getKind() == NestedNameSpecifier::Kind::Type &&
           Q.getAsType()->getAs<TemplateTypeParmType>();
  }
  const auto *Member = Node->ASTNode.get<CXXDependentScopeMemberExpr>();
  if (!Member || Member->isImplicitAccess() ||
      Member->getMemberLoc() != Tok.location())
    return false;
  // A recovery expression provides no receiver identity. Looking up the
  // spelling alone would allow fields from unrelated classes into the list.
  if (Member->getBase()->containsErrors())
    return true;
  auto Object = Member->getBase()->getType().getNonReferenceType();
  if (Member->isArrow() && Object->isPointerType())
    Object = Object->getPointeeType();
  return Object->getAs<TemplateTypeParmType>() != nullptr;
}

} // namespace

std::vector<LocatedSymbol> locateSymbolTextually(const SpelledWord &Word,
                                                 ParsedAST &AST,
                                                 const SymbolIndex *Index,
                                                 llvm::StringRef MainFilePath,
                                                 ASTNodeKind NodeKind) {
  // Don't use heuristics if this is a real identifier, or not an
  // identifier.
  // Exception: dependent names, because those may have useful textual
  // matches that AST-based heuristics cannot find.
  if ((Word.ExpandedToken && !isDependentName(NodeKind)) ||
      !Word.LikelyIdentifier || !Index)
    return {};
  // We don't want to handle words in string literals. (It'd be nice to list
  // *allowed* token kinds explicitly, but comment Tokens aren't retained).
  if (Word.PartOfSpelledToken &&
      isStringLiteral(Word.PartOfSpelledToken->kind()))
    return {};

  const auto &SM = AST.getSourceManager();
  // Look up the selected word in the index.
  FuzzyFindRequest Req;
  Req.Query = Word.Text.str();
  Req.ProximityPaths = {MainFilePath.str()};
  // Find the namespaces to query by lexing the file.
  Req.Scopes =
      visibleNamespaces(sourcePrefix(Word.Location, SM), AST.getLangOpts());
  // FIXME: For extra strictness, consider AnyScope=false.
  Req.AnyScope = true;
  // We limit the results to 3 further below. This limit is to avoid fetching
  // too much data, while still likely having enough for 3 results to remain
  // after additional filtering.
  Req.Limit = 10;
  bool TooMany = false;
  // If the spelling is qualified by an identifier that names a namespace in
  // the index (ranges::equal_to), do not let same-named declarations from a
  // different namespace win the textual tie-break.
  StringRef Qualifier;
  {
    StringRef Prefix = sourcePrefix(Word.Location, SM).rtrim();
    if (Prefix.ends_with("::")) {
      StringRef Before = Prefix.drop_back(2).rtrim();
      size_t I = Before.size();
      auto IsIdent = [](char C) {
        return (C >= 'a' && C <= 'z') || (C >= 'A' && C <= 'Z') ||
               (C >= '0' && C <= '9') || C == '_';
      };
      while (I > 0 && IsIdent(Before[I - 1]))
        --I;
      if (I < Before.size() && !(Before[I] >= '0' && Before[I] <= '9'))
        Qualifier = Before.substr(I);
    }
  }
  std::string QualifierNeedle = "::" + Qualifier.str() + "::";
  struct ScoredLocatedSymbol {
    float Score;
    LocatedSymbol Symbol;
    bool QualifierMatch;
  };
  std::vector<ScoredLocatedSymbol> ScoredResults;
  Index->fuzzyFind(Req, [&](const Symbol &Sym) {
    // Only consider exact name matches, including case.
    // This is to avoid too many false positives.
    // We could relax this in the future (e.g. to allow for typos) if we make
    // the query more accurate by other means.
    if (Sym.Name != Word.Text)
      return;

    // A spelling from an earlier #define can survive in the index after
    // #undef. Use the actual directive history for this translation unit.
    if (Sym.SymInfo.Kind == index::SymbolKind::Macro && Word.SpelledToken) {
      auto &PP = AST.getPreprocessor();
      auto *II = PP.getIdentifierInfo(Word.Text);
      if (II->hadMacroDefinition() && !locateMacroAt(*Word.SpelledToken, PP)) {
        // A #ifndef guard deliberately precedes the definition. Other
        // providers of the same guard can be present in the project index.
        auto Prefix = sourcePrefix(Word.Location, SM).rsplit('\n').second.ltrim();
        if (!Prefix.consume_front("#") || Prefix.trim() != "ifndef" ||
            !PP.isMacroDefined(II))
          return;
      }
    }

    // Exclude constructor results. They have the same name as the class,
    // but we don't have enough context to prefer them over the class.
    if (Sym.SymInfo.Kind == index::SymbolKind::Constructor)
      return;

    auto MaybeDeclLoc =
        indexToLSPLocation(Sym.CanonicalDeclaration, MainFilePath);
    if (!MaybeDeclLoc) {
      log("locateSymbolNamedTextuallyAt: {0}", MaybeDeclLoc.takeError());
      return;
    }
    LocatedSymbol Located;
    Located.PreferredDeclaration = *MaybeDeclLoc;
    Located.Name = (Sym.Name + Sym.TemplateSpecializationArgs).str();
    Located.ID = Sym.ID;
    if (Sym.Definition) {
      auto MaybeDefLoc = indexToLSPLocation(Sym.Definition, MainFilePath);
      if (!MaybeDefLoc) {
        log("locateSymbolNamedTextuallyAt: {0}", MaybeDefLoc.takeError());
        return;
      }
      Located.PreferredDeclaration = *MaybeDefLoc;
      Located.Definition = *MaybeDefLoc;
    }

    if (ScoredResults.size() >= 5) {
      // If we have more than 5 results, don't return anything,
      // as confidence is too low.
      // FIXME: Alternatively, try a stricter query?
      TooMany = true;
      return;
    }

    SymbolQualitySignals Quality;
    Quality.merge(Sym);
    SymbolRelevanceSignals Relevance;
    Relevance.Name = Sym.Name;
    Relevance.Query = SymbolRelevanceSignals::Generic;
    Relevance.merge(Sym);
    auto Score = evaluateSymbolAndRelevance(Quality.evaluateHeuristics(),
                                            Relevance.evaluateHeuristics());
    dlog("locateSymbolNamedTextuallyAt: {0}{1} = {2}\n{3}{4}\n", Sym.Scope,
         Sym.Name, Score, Quality, Relevance);

    bool QualifierMatch =
        Qualifier.empty() || Sym.Scope == Qualifier.str() + "::" ||
        llvm::StringRef(Sym.Scope).contains(QualifierNeedle);
    ScoredResults.push_back({Score, std::move(Located), QualifierMatch});
  });

  if (!Qualifier.empty()) {
    bool AnyNamespaceMatch = llvm::any_of(
        ScoredResults, [](const ScoredLocatedSymbol &R) {
          return R.QualifierMatch;
        });
    if (AnyNamespaceMatch)
      llvm::erase_if(ScoredResults, [](const ScoredLocatedSymbol &R) {
        return !R.QualifierMatch;
      });
  }
  if (TooMany) {
    vlog("Heuristic index lookup for {0} returned too many candidates, ignored",
         Word.Text);
    return {};
  }

  llvm::sort(ScoredResults,
             [](const ScoredLocatedSymbol &A, const ScoredLocatedSymbol &B) {
               return A.Score > B.Score;
             });
  std::vector<LocatedSymbol> Results;
  for (auto &Res : std::move(ScoredResults))
    Results.push_back(std::move(Res.Symbol));
  if (Results.empty())
    vlog("No heuristic index definition for {0}", Word.Text);
  else
    log("Found definition heuristically in index for {0}", Word.Text);
  return Results;
}

const syntax::Token *findNearbyIdentifier(const SpelledWord &Word,
                                          const syntax::TokenBuffer &TB) {
  // Don't use heuristics if this is a real identifier.
  // Unlikely identifiers are OK if they were used as identifiers nearby.
  if (Word.ExpandedToken)
    return nullptr;
  // We don't want to handle words in string literals. (It'd be nice to list
  // *allowed* token kinds explicitly, but comment Tokens aren't retained).
  if (Word.PartOfSpelledToken &&
      isStringLiteral(Word.PartOfSpelledToken->kind()))
    return {};

  const SourceManager &SM = TB.sourceManager();
  // We prefer the closest possible token, line-wise. Backwards is penalized.
  // Ties are implicitly broken by traversal order (first-one-wins).
  auto File = SM.getFileID(Word.Location);
  unsigned WordLine = SM.getSpellingLineNumber(Word.Location);
  auto Cost = [&](SourceLocation Loc) -> unsigned {
    assert(SM.getFileID(Loc) == File && "spelled token in wrong file?");
    unsigned Line = SM.getSpellingLineNumber(Loc);
    return Line >= WordLine ? Line - WordLine : 2 * (WordLine - Line);
  };
  const syntax::Token *BestTok = nullptr;
  unsigned BestCost = -1;
  // Search bounds are based on word length:
  // - forward: 2^N lines
  // - backward: 2^(N-1) lines.
  unsigned MaxDistance =
      1U << std::min<unsigned>(Word.Text.size(),
                               std::numeric_limits<unsigned>::digits - 1);
  // Line number for SM.translateLineCol() should be one-based, also
  // SM.translateLineCol() can handle line number greater than
  // number of lines in the file.
  // - LineMin = max(1, WordLine + 1 - 2^(N-1))
  // - LineMax = WordLine + 1 + 2^N
  unsigned LineMin =
      WordLine + 1 <= MaxDistance / 2 ? 1 : WordLine + 1 - MaxDistance / 2;
  unsigned LineMax = WordLine + 1 + MaxDistance;
  SourceLocation LocMin = SM.translateLineCol(File, LineMin, 1);
  assert(LocMin.isValid());
  SourceLocation LocMax = SM.translateLineCol(File, LineMax, 1);
  assert(LocMax.isValid());

  // Updates BestTok and BestCost if Tok is a good candidate.
  // May return true if the cost is too high for this token.
  auto Consider = [&](const syntax::Token &Tok) {
    if (Tok.location() < LocMin || Tok.location() > LocMax)
      return true; // we are too far from the word, break the outer loop.
    if (!(Tok.kind() == tok::identifier && Tok.text(SM) == Word.Text))
      return false;
    // No point guessing the same location we started with.
    if (Tok.location() == Word.Location)
      return false;
    // We've done cheap checks, compute cost so we can break the caller's loop.
    unsigned TokCost = Cost(Tok.location());
    if (TokCost >= BestCost)
      return true; // causes the outer loop to break.
    // Allow locations that might be part of the AST, and macros (even if empty)
    // but not things like disabled preprocessor sections.
    if (!(tokenSpelledAt(Tok.location(), TB) || TB.expansionStartingAt(&Tok)))
      return false;
    // We already verified this token is an improvement.
    BestCost = TokCost;
    BestTok = &Tok;
    return false;
  };
  auto SpelledTokens = TB.spelledTokens(File);
  // Find where the word occurred in the token stream, to search forward & back.
  auto *I = llvm::partition_point(SpelledTokens, [&](const syntax::Token &T) {
    assert(SM.getFileID(T.location()) == SM.getFileID(Word.Location));
    return T.location() < Word.Location; // Comparison OK: same file.
  });
  // Search for matches after the cursor.
  for (const syntax::Token &Tok : llvm::ArrayRef(I, SpelledTokens.end()))
    if (Consider(Tok))
      break; // costs of later tokens are greater...
  // Search for matches before the cursor.
  for (const syntax::Token &Tok :
       llvm::reverse(llvm::ArrayRef(SpelledTokens.begin(), I)))
    if (Consider(Tok))
      break;

  if (BestTok)
    vlog(
        "Word {0} under cursor {1} isn't a token (after PP), trying nearby {2}",
        Word.Text, Word.Location.printToString(SM),
        BestTok->location().printToString(SM));

  return BestTok;
}

bool isDependentHeaderMember(ParsedAST &AST, Position Pos) {
  auto Loc = sourceLocationInMainFile(AST.getSourceManager(), Pos);
  if (!Loc) {
    llvm::consumeError(Loc.takeError());
    return false;
  }
  auto *Tok = syntax::spelledIdentifierTouching(*Loc, AST.getTokens());
  if (!Tok)
    return false;
  auto Tokens = AST.getTokens().spelledTokens(AST.getSourceManager().getMainFileID());
  if (Tok == Tokens.begin() ||
      (Tok[-1].kind() != tok::period && Tok[-1].kind() != tok::arrow &&
       Tok[-1].kind() != tok::coloncolon))
    return false;
  unsigned Begin = AST.getSourceManager().getFileOffset(Tok->location());
  auto Tree = SelectionTree::createRight(AST.getASTContext(), AST.getTokens(),
                                        Begin, Begin + Tok->length());
  auto *Node = Tree.commonAncestor();
  if (!Node)
    return false;
  if (auto *M = Node->ASTNode.get<CXXDependentScopeMemberExpr>())
    return M->getMemberLoc() == Tok->location();
  if (auto *R = Node->ASTNode.get<DependentScopeDeclRefExpr>())
    return R->getLocation() == Tok->location();
  return false;
}

std::vector<LocatedSymbol> HeaderBindings::lookup(Position Pos) const {
  auto It = References.upper_bound(Pos);
  if (It == References.begin())
    return {};
  const auto &Ref = std::prev(It)->second;
  if (!Ref.Spelling.contains(Pos))
    return {};
  return Ref.Targets;
}

// Index the real TU only when the standalone header AST and stored references
// cannot answer a query. Standard shards deliberately omit block locals and
// template parameters. Replaying the includer also preserves lexical scopes
// and repeated inclusions without fabricating a prefix or adjusting offsets.
HeaderBindings collectHeaderBindings(PathRef Header, const ParseInputs &Inputs,
                                     bool IncludeSystemRefs) {
  class Consumer final : public index::IndexDataConsumer {
    PathRef Header;
    bool SystemRefs;
    OptionalFileEntryRef Entry;
    ASTContext *Ctx = nullptr;
    Preprocessor *PP = nullptr;
    SmallVector<std::pair<SourceLocation, IdentifierInfo *>> DeferredMacros;

    // The indexer reports ordinary references, but it cannot emit a USR
    // for an unresolved dependent name. Resolve those on the containing
    // translation unit before discarding it, using Clang's resolver.
    void recordDependentNames(const Stmt *S, HeuristicResolver &Resolver) {
      if (!S)
        return;
      if (auto *Ref = dyn_cast<DependentScopeDeclRefExpr>(S)) {
        auto Loc = Ref->getLocation();
        if (inHeader(Loc) && Ref->getDeclName().isIdentifier()) {
          for (auto *D : Resolver.resolveDeclRefExpr(Ref))
            handleDeclOccurrence(D, unsigned(index::SymbolRole::Reference), {},
                                 Loc, {});
        }
      }
      for (auto *Child : S->children())
        recordDependentNames(Child, Resolver);
    }

    bool inHeader(SourceLocation Loc) const {
      if (!Entry || Loc.isInvalid() || !Loc.isFileID())
        return false;
      const auto &SM = Ctx->getSourceManager();
      auto File = SM.getFileEntryRefForID(SM.getFileID(Loc));
      return File && *File == *Entry;
    }

    void recordMacro(SourceLocation Loc, StringRef Name, const MacroInfo *MI) {
      auto &SM = Ctx->getSourceManager();
      auto Target = makeLocation(*Ctx, MI->getDefinitionLoc(), Header);
      if (!Target)
        return;
      auto Length = Lexer::MeasureTokenLength(Loc, SM, Ctx->getLangOpts());
      auto Spelling = halfOpenToRange(
          SM, CharSourceRange::getCharRange(Loc, Loc.getLocWithOffset(Length)));
      auto &Ref = Result.References[Spelling.start];
      Ref.Spelling = Spelling;
      Ref.Targets = {{Name.str(), *Target, *Target, getSymbolID(Name, MI, SM)}};
    }

  public:
    HeaderBindings Result;
    Consumer(PathRef Header, bool SystemRefs)
        : Header(Header), SystemRefs(SystemRefs) {}
    void initialize(ASTContext &C) override {
      Ctx = &C;
      Entry = C.getSourceManager().getFileManager().getOptionalFileRef(Header);
    }
    void setPreprocessor(std::shared_ptr<Preprocessor> P) override {
      PP = P.get();
    }
    bool handleMacroOccurrence(const IdentifierInfo *Name, const MacroInfo *MI,
                               index::SymbolRoleSet Roles,
                               SourceLocation Loc) override {
      // Arguments adjacent to ## are rescanned after pasting. A nested
      // macro can therefore have a macro location even though its original
      // spelling is a physical argument token in the requested header.
      if (Loc.isMacroID() && (Roles & unsigned(index::SymbolRole::Reference))) {
        auto &SM = Ctx->getSourceManager();
        if (!SM.isMacroArgExpansion(Loc))
          return true;
        Loc = SM.getSpellingLoc(Loc);
        clang::Token Tok;
        if (!inHeader(Loc) ||
            Lexer::getRawToken(Loc, Tok, SM, Ctx->getLangOpts()) ||
            Lexer::getSpelling(Tok, SM, Ctx->getLangOpts()) != Name->getName())
          return true;
      }
      if (!MI || !inHeader(Loc))
        return true;
      if (Roles & unsigned(index::SymbolRole::Reference)) {
        recordMacro(Loc, Name->getName(), MI);
      } else if (Roles & unsigned(index::SymbolRole::Definition)) {
        // Unexpanded replacement lists have no MacroExpands event. Use the
        // same location-aware preprocessor lookup as ordinary clangd F12.
        auto Body = MI->tokens();
        for (size_t I = 0; I < Body.size(); ++I) {
          const auto &T = Body[I];
          if (!T.is(tok::identifier) || !T.getLocation().isFileID() ||
              T.getIdentifierInfo() == Name ||
              MI->getParameterNum(T.getIdentifierInfo()) >= 0 ||
              (I && Body[I - 1].isOneOf(tok::hash, tok::hashhash)) ||
              (I + 1 < Body.size() && Body[I + 1].is(tok::hashhash)))
            continue;
          if (auto M = locateMacroAt(syntax::Token(T), *PP))
            recordMacro(T.getLocation(), M->Name, M->Info);
          else
            DeferredMacros.emplace_back(T.getLocation(), T.getIdentifierInfo());
        }
      }
      return true;
    }
    void finish() override {
      // Replacement tokens with no binding at the definition can acquire
      // one later. Keep only macros still active at the end of this TU.
      for (auto [Loc, ID] : DeferredMacros)
        if (auto *MI = PP->getMacroInfo(ID))
          if (Ctx->getSourceManager().isBeforeInTranslationUnit(
                  Loc, MI->getDefinitionLoc()))
            recordMacro(Loc, ID->getName(), MI);
    }
    bool handleDeclOccurrence(const Decl *D, index::SymbolRoleSet Roles,
                              ArrayRef<index::SymbolRelation>,
                              SourceLocation Loc, ASTNodeInfo Node) override {
      // Indexing can omit type locations in an alias or parameter. Visit the
      // original declaration (not its canonical redeclaration in another TU).
      if (!SystemRefs && inHeader(Loc) && Node.OrigD &&
          (Roles & (unsigned(index::SymbolRole::Declaration) |
                    unsigned(index::SymbolRole::Definition))) &&
          isa<FunctionDecl, TypedefNameDecl, VarDecl>(Node.OrigD)) {
        findExplicitReferences(Node.OrigD, [&](ReferenceLoc Ref) {
          if (Ref.IsDecl || !inHeader(Ref.NameLoc))
            return;
          for (const auto *Target : Ref.Targets)
            handleDeclOccurrence(Target, unsigned(index::SymbolRole::Reference),
                                 {}, Ref.NameLoc, {});
        }, nullptr);
      }
      if (SystemRefs && inHeader(Loc) &&
          (Roles & unsigned(index::SymbolRole::Definition))) {
        auto *FD = dyn_cast_or_null<FunctionDecl>(Node.OrigD);
        if (FD && FD->isDependentContext() &&
            FD->doesThisDeclarationHaveABody()) {
          HeuristicResolver Resolver(*Ctx);
          recordDependentNames(FD->getBody(), Resolver);
        }
      }
      if (SystemRefs && Entry &&
          (Roles & unsigned(index::SymbolRole::Declaration))) {
        // The canonical decl may be implicit. The spelling of the actual
        // SDK redeclaration is inside a __MACHINE(...) macro argument.
        auto *FD = dyn_cast_or_null<FunctionDecl>(Node.OrigD);
        if (FD && !FD->isImplicit() && !FD->isInvalidDecl() &&
            FD->getIdentifier() &&
            (FD->getBuiltinID() ||
             llvm::sys::path::filename(Header).equals_insensitive(
                 "intrin0.inl.h"))) {
          auto &SM = Ctx->getSourceManager();
          auto Spell = SM.getSpellingLoc(FD->getLocation());
          if (inHeader(Spell))
            if (auto L = makeLocation(*Ctx, Spell, Header)) {
              LocatedSymbol S{FD->getNameAsString(), *L, std::nullopt,
                              getSymbolID(FD)};
              if (FD->getBuiltinID())
                Result.Builtins.try_emplace(FD->getBuiltinID(), S);
              Result.IntrinsicDeclarations.try_emplace(FD->getNameAsString(),
                                                       std::move(S));
            }
        }
      }
      // A using-alias declaration in a fragment can disappear entirely
      // from the standalone AST. Preserve its actual declaration location.
      bool Alias = !SystemRefs && Node.OrigD && isa<TypeAliasDecl>(Node.OrigD) &&
                   (Roles & (unsigned(index::SymbolRole::Declaration) |
                             unsigned(index::SymbolRole::Definition)));
      if (!Entry || (!(Roles & unsigned(index::SymbolRole::Reference)) && !Alias) ||
          Loc.isInvalid())
        return true;
      auto &SM = Ctx->getSourceManager();
      Loc = SM.getSpellingLoc(Loc);
      if (!inHeader(Loc))
        return true;
      const auto *ND = dyn_cast<NamedDecl>(Alias ? Node.OrigD : D);
      if (!SystemRefs && isa_and_nonnull<UsingShadowDecl>(ND))
        ND = ND->getUnderlyingDecl();
      if (!ND || !ND->getIdentifier() || ND->isInvalidDecl() ||
          (ND->isImplicit() && !isa<TypedefNameDecl>(ND)))
        return true;
      clang::Token Tok;
      if (Lexer::getRawToken(Loc, Tok, SM, Ctx->getLangOpts()) ||
          Lexer::getSpelling(Tok, SM, Ctx->getLangOpts()) != ND->getName())
        return true;
      auto *Preferred = getPreferredDecl(ND);
      // A namespace can have many equivalent definitions. Its own block
      // in this header gives a closer target than an unrelated includer.
      if (auto *NS = dyn_cast<NamespaceDecl>(ND))
        for (auto *Block : NS->redecls())
          if (inHeader(Block->getLocation()) &&
              SM.isBeforeInTranslationUnit(Block->getLocation(), Loc) &&
              (!inHeader(Preferred->getLocation()) ||
               SM.isBeforeInTranslationUnit(Preferred->getLocation(),
                                            Block->getLocation())))
            Preferred = Block;
      if (Preferred->isImplicit())
        return true;
      auto Target = makeLocation(*Ctx, nameLocation(*Preferred, SM), Header);
      if (!Target)
        return true;
      auto Source =
          halfOpenToRange(SM, CharSourceRange::getCharRange(
                                  Loc, Loc.getLocWithOffset(Tok.getLength())));
      auto &Ref = Result.References[Source.start];
      Ref.Spelling = Source;
      Ref.IsNamespace = isa<NamespaceDecl>(Preferred);
      LocatedSymbol S{ND->getNameAsString(), *Target, std::nullopt,
                      getSymbolID(ND)};
      if (!isa<NamespaceDecl>(Preferred))
        if (auto *Def = getDefinition(Preferred))
          S.Definition = makeLocation(*Ctx, nameLocation(*Def, SM), Header);
      if (!llvm::any_of(Ref.Targets, [&](const LocatedSymbol &Prev) {
            return Prev.PreferredDeclaration == S.PreferredDeclaration &&
                   Prev.Definition == S.Definition;
          }))
        Ref.Targets.push_back(std::move(S));
      return true;
    }
  };
  auto &Cmd = Inputs.CompileCommand;
  auto FS = Inputs.TFS->view(Cmd.Directory);
  auto Buf = FS->getBufferForFile(Cmd.Filename);
  if (!Buf)
    return {};
  if (Cmd.Filename == Header && !Inputs.Contents.empty())
    *Buf = llvm::MemoryBuffer::getMemBufferCopy(Inputs.Contents, Header);
  IgnoreDiagnostics Diags;
  auto CI = buildCompilerInvocation(Inputs, Diags);
  if (!CI)
    return {};
  // Replay a fragment in the same import context as its actual includer.
  // Keep the prerequisite modules alive until the action has finished.
  std::unique_ptr<PrerequisiteModules> Modules;
  if (Inputs.ModulesManager) {
    Modules = Inputs.ModulesManager->buildPrerequisiteModulesFor(
        Cmd.Filename, *Inputs.TFS);
    Modules->adjustHeaderSearchOptions(CI->getHeaderSearchOpts());
  }
  auto Clang = prepareCompilerInstance(std::move(CI), nullptr, std::move(*Buf),
                                       std::move(FS), Diags);
  if (!Clang)
    return {};
  index::IndexingOptions Opts;
  if (IncludeSystemRefs)
    Opts.SystemSymbolFilter =
        index::IndexingOptions::SystemSymbolFilterKind::All;
  Opts.IndexFunctionLocals = true;
  Opts.IndexTemplateParameters = true;
  Opts.IndexParametersInDeclarations = true;
  Opts.IndexMacros = IncludeSystemRefs;
  Opts.DeferIndexingToEndOfTranslationUnit = true;
  auto Collector = std::make_shared<Consumer>(Header, IncludeSystemRefs);
  auto Action = index::createIndexingAction(Collector, Opts);
  if (!IncludeSystemRefs && Header != Cmd.Filename) {
    class WithInstances final : public WrapperFrontendAction {
      std::vector<InstantiatedMember> &Members;
    public:
      WithInstances(std::unique_ptr<FrontendAction> Action,
                    std::vector<InstantiatedMember> &Members)
          : WrapperFrontendAction(std::move(Action)), Members(Members) {}
      std::unique_ptr<ASTConsumer> CreateASTConsumer(CompilerInstance &CI,
                                                   StringRef File) override {
        return trackInstantiatedMembers(
            WrapperFrontendAction::CreateASTConsumer(CI, File), Members);
      }
    };
    Action = std::make_unique<WithInstances>(std::move(Action),
                                             Collector->Result.Instances);
  }
  if (!Action->BeginSourceFile(*Clang, Clang->getFrontendOpts().Inputs.front()))
    return {};
  auto Err = Action->Execute();
  Action->EndSourceFile();
  if (Err) {
    elog("Header context failed for {0}: {1}", Header, std::move(Err));
    return {};
  }
  log("Header bindings: {0} via {1}, {2} positions", Header, Cmd.Filename,
      Collector->Result.References.size());
  return std::move(Collector->Result);
}

// Resolve the SDK through this command's actual system search directories.
// A same-named project file, or an explicitly configured header, must retain
// its own command. Clang verifies that the selected parent really includes
// this FileEntry, and the consumer records only exact spelled references.
static HeaderBindings sdkBindings(ParsedAST &AST, const ParseInputs &Inputs,
                                  bool Intrinsics, bool Builtins) {
  auto File = AST.tuPath();
  auto &FM = AST.getSourceManager().getFileManager();
  auto Dir = FM.getOptionalDirectoryRef(llvm::sys::path::parent_path(File));
  if (!Dir)
    return {};
  auto &HS = AST.getPreprocessor().getHeaderSearchInfo();
  if (std::none_of(
          HS.system_dir_begin(), HS.system_dir_end(),
          [&](const DirectoryLookup &D) { return D.getDirRef() == Dir; }))
    return {};
  auto Sibling = [&](llvm::StringRef Name) {
    llvm::SmallString<256> P(Dir->getName());
    llvm::sys::path::append(P, Name);
    return P.str().str();
  };
  // Do not confuse Clang's resource headers with the MSVC SDK.
  auto Name = llvm::sys::path::filename(File);
  bool KeywordCheck = Name.equals_insensitive("xkeycheck.h");
  bool Cancellation = Name.equals_insensitive("pplcancellation_token.h");
  if (!FM.getOptionalFileRef(
          Sibling(Intrinsics || Builtins || KeywordCheck || Cancellation
                      ? "vcruntime.h"
                      : "corecrt.h")))
    return {};
  std::string Parent;
  if (Builtins)
    Parent = Sibling("intrin0.h");
  else if (Intrinsics)
    Parent = Sibling("intrin.h");
  else if (KeywordCheck)
    Parent = Sibling("yvals_core.h");
  else if (Cancellation)
    Parent = Sibling("pplwin.h");
  else
    Parent =
        Sibling((Name.drop_back(StringRef("_internal.h").size()) + ".h").str());
  if (!FM.getOptionalFileRef(Parent))
    return {};
  ParseInputs Context;
  Context.TFS = Inputs.TFS;
  Context.CompileCommand =
      tooling::transferCompileCommand(Inputs.CompileCommand, Parent);
  // Only when browsing MSVC's own intrinsic headers: Clang normally shadows
  // these with its resource headers. Keep the original driver, defines,
  // architecture and flags for the rest of the project.
  if (Intrinsics || Builtins) {
    auto &Args = Context.CompileCommand.CommandLine;
    bool CL =
        llvm::is_contained(Args, "--driver-mode=cl") ||
        llvm::sys::path::filename(Args.front()).equals_insensitive("cl.exe");
    Args.insert(Args.begin() + 1,
                CL ? "/clang:-nobuiltininc" : "-nobuiltininc");
  }
  return collectHeaderBindings(Builtins ? Sibling("intrin0.inl.h") : File,
                               Context, /*IncludeSystemRefs=*/true);
}

static bool isDiscardedArgument(const SpelledWord &, const ParsedAST &);

// An SDK header may only include <iosfwd>, for example. Parse the standard
// provider chosen by Clang using the same target and flags. Retain method
// locations and arities only, never the secondary compiler or its AST.
static HeaderBindings::Methods providerMethods(ParsedAST &AST,
                                               const ParseInputs &Inputs,
                                               StringRef Name,
                                               StringRef Trait = {},
                                               StringRef Scope = "std::") {
  auto Std = tooling::stdlib::Symbol::named(Scope, Name);
  if (!Std || !Std->header())
    return {};
  llvm::SmallString<256> Path(llvm::sys::path::parent_path(AST.tuPath()));
  llvm::sys::path::append(Path, Std->header()->name().drop_front().drop_back());
  ParseInputs Context;
  Context.TFS = Inputs.TFS;
  Context.CompileCommand =
      tooling::transferCompileCommand(Inputs.CompileCommand, Path);
  auto FS = Inputs.TFS->view(Context.CompileCommand.Directory);
  auto Buf = FS->getBufferForFile(Path);
  if (!Buf)
    return {};
  IgnoreDiagnostics Diags;
  auto CI = buildCompilerInvocation(Context, Diags);
  if (!CI)
    return {};
  auto Clang = prepareCompilerInstance(std::move(CI), nullptr, std::move(*Buf),
                                       std::move(FS), Diags);
  SyntaxOnlyAction Action;
  if (!Clang ||
      !Action.BeginSourceFile(*Clang, Clang->getFrontendOpts().Inputs.front()))
    return {};
  HeaderBindings::Methods Methods;
  if (auto Err = Action.Execute()) {
    elog("Standard header lookup failed for {0}: {1}", Path, std::move(Err));
  } else {
    auto &Ctx = Clang->getASTContext();
    auto &SM = Ctx.getSourceManager();
    HeuristicResolver Resolver(Ctx);
    llvm::SmallPtrSet<const CXXRecordDecl *, 8> Seen;
    auto Collect = [&](auto &&Self, const CXXRecordDecl *RD) -> void {
      if (!RD || !(RD = RD->getDefinition()) || !Seen.insert(RD).second)
        return;
      if (!Trait.empty())
        for (auto *Field : RD->fields()) {
          if (!Field->getIdentifier() || Field->getAccess() != AS_public)
            continue;
          if (auto L = makeLocation(Ctx, nameLocation(*Field, SM), Path))
            Methods[Field->getNameAsString()].push_back(
                {{Field->getNameAsString(), *L, std::nullopt,
                  getSymbolID(Field)},
                 0,
                 0,
                 true});
        }
      for (auto *D : RD->decls()) {
        if (!Trait.empty())
          break;
        if (auto *Template = dyn_cast<FunctionTemplateDecl>(D))
          D = Template->getTemplatedDecl();
        auto *M = dyn_cast<CXXMethodDecl>(D);
        if (!M)
          continue;
        if (!M->getIdentifier() || M->isImplicit() || M->isInvalidDecl() ||
            M->getAccess() != AS_public || M->isDeleted())
          continue;
        const FunctionDecl *Def = M->getDefinition();
        if (auto L = makeLocation(Ctx, nameLocation(Def ? *Def : *M, SM), Path))
          Methods[M->getNameAsString()].push_back(
              {{M->getNameAsString(), *L, std::nullopt, getSymbolID(M)},
               M->getMinRequiredArguments(),
               M->getNumParams(),
               M->isConst()});
      }
      for (const auto &B : RD->bases())
        if (B.getAccessSpecifier() == AS_public)
          Self(Self, dyn_cast_or_null<CXXRecordDecl>(
                         Resolver.resolveTypeToTagDecl(B.getType())));
    };
    DeclContext *NS = Ctx.getTranslationUnitDecl();
    while (NS && !Scope.empty()) {
      auto [Part, Rest] = Scope.split("::");
      auto Names = NS->lookup(&Ctx.Idents.get(Part));
      NS = Names.isSingleResult() ? dyn_cast<NamespaceDecl>(*Names.begin())
                                  : nullptr;
      Scope = Rest;
    }
    if (NS)
        for (auto *Candidate :
             NS->lookup(&Ctx.Idents.get(Trait.empty() ? Name : Trait))) {
          if (auto *Record = dyn_cast<CXXRecordDecl>(Candidate))
            Collect(Collect, Record);
          if (auto *Template = dyn_cast<ClassTemplateDecl>(Candidate))
            Collect(Collect, Template->getTemplatedDecl());
          if (auto *VT = dyn_cast<VarTemplateDecl>(Candidate)) {
            SmallVector<VarTemplatePartialSpecializationDecl *> Parts;
            VT->getPartialSpecializations(Parts);
            for (auto *Part : Parts) {
              auto *Init = Part->getInit();
              bool Enabled = false;
              if (!Init || Init->isValueDependent() ||
                  !Init->EvaluateAsBooleanCondition(Enabled, Ctx) || !Enabled ||
                  !Part->getTemplateArgs().size())
                continue;
              auto &Arg = Part->getTemplateArgs()[0];
              if (Arg.getKind() == TemplateArgument::Type)
                Collect(Collect,
                        dyn_cast_or_null<CXXRecordDecl>(
                            Resolver.resolveTypeToTagDecl(Arg.getAsType())));
            }
          }
        }
  }
  Action.EndSourceFile();
  return Methods;
}

// The MSVC implementation tests the vector<bool> iterator trait in
// <algorithm>, but its true specializations live in <vector>. Only follow
// a positive conjunct testing decltype of this exact variable.
static bool guardedVectorIterator(const SelectionTree::Node *Node,
                                  const Expr *Base) {
  auto *Ref = dyn_cast<DeclRefExpr>(Base->IgnoreParenImpCasts());
  if (!Ref)
    return false;
  auto Positive = [&](auto &&Self, const Expr *E) -> bool {
    E = E->IgnoreParenImpCasts();
    if (auto *B = dyn_cast<BinaryOperator>(E))
      return B->getOpcode() == BO_LAnd &&
             (Self(Self, B->getLHS()) || Self(Self, B->getRHS()));
    auto *U = dyn_cast<UnresolvedLookupExpr>(E);
    if (!U || U->getNumDecls() != 1 || U->template_arguments().empty())
      return false;
    auto *V = dyn_cast<VarTemplateDecl>(*U->decls_begin());
    if (!V || !V->isInStdNamespace() || V->getName() != "_Is_vb_iterator")
      return false;
    auto &Arg = U->template_arguments().front().getArgument();
    if (Arg.getKind() != TemplateArgument::Type)
      return false;
    auto *DT = dyn_cast<DecltypeType>(Arg.getAsType().getTypePtr());
    auto *Tested = DT ? dyn_cast<DeclRefExpr>(
                            DT->getUnderlyingExpr()->IgnoreParenImpCasts())
                      : nullptr;
    return Tested && Tested->getDecl() == Ref->getDecl();
  };
  for (auto *P = Node; P && P->Parent; P = P->Parent)
    if (auto *If = P->Parent->ASTNode.get<IfStmt>())
      if (If->isConstexpr() && If->getThen() == P->ASTNode.get<Stmt>() &&
          Positive(Positive, If->getCond()))
        return true;
  return false;
}

static void rememberDefaultTypes(const SelectionTree::Node *, QualType,
                                 llvm::function_ref<void(QualType)>,
                                 const DeclContext *);

static std::vector<LocatedSymbol>
forwardDeclaredMember(ParsedAST &AST, const ParseInputs &Inputs,
                      const SpelledWord &Word) {
  auto *Tok = Word.SpelledToken;
  auto &SM = AST.getSourceManager();
  auto Tokens = AST.getTokens().spelledTokens(SM.getMainFileID());
  if (!Tok || !Word.ExpandedToken || Tok == Tokens.begin() ||
      Tok + 1 == Tokens.end() ||
      (Tok[-1].kind() != tok::period && Tok[-1].kind() != tok::arrow) ||
      !systemHeader(AST))
    return {};
  unsigned Offset = SM.getFileOffset(Word.Location);
  auto Tree = SelectionTree::createRight(AST.getASTContext(), AST.getTokens(),
                                         Offset, Offset + Tok->length());
  auto *Node = Tree.commonAncestor();
  if (!Node || !Node->Parent)
    return {};
  auto *Member = Node->ASTNode.get<CXXDependentScopeMemberExpr>();
  auto *Call = Node->Parent->ASTNode.get<CallExpr>();
  if (!Member || Member->isImplicitAccess())
    return {};
  if (!Call || Tok[1].kind() != tok::l_paren) {
    if (!guardedVectorIterator(Node, Member->getBase()))
      return {};
    if (!AST.SDKBindings)
      AST.SDKBindings = std::make_unique<HeaderBindings>();
    auto [It, Added] =
        AST.SDKBindings->ForwardDeclarations.try_emplace("_Is_vb_iterator");
    if (Added)
      It->second = providerMethods(AST, Inputs, "vector", It->first);
    auto Found = It->second.find(Word.Text.str());
    if (Found != It->second.end() && Found->second.size() == 1)
      return {Found->second.front().Symbol};
    return {};
  }
  auto Object = Member->getBase()->getType().getNonReferenceType();
  if (Member->isArrow() && Object->isPointerType())
    Object = Object->getPointeeType();
  const auto *RD = dyn_cast_or_null<CXXRecordDecl>(
      AST.getHeuristicResolver()->resolveTypeToTagDecl(Object));
  if (!RD) {
    // An inherited typedef may be written as typename Stream<T>::Facet.
    // Check its declaration in the qualifier, including public bases.
    if (auto *DN = Object->getAs<DependentNameType>()) {
      auto Qual = DN->getQualifier();
      auto *Q = Qual.getKind() == NestedNameSpecifier::Kind::Type
                    ? Qual.getAsType()
                    : nullptr;
      auto *H = AST.getHeuristicResolver();
      auto *Owner = Q ? dyn_cast_or_null<CXXRecordDecl>(
                            H->resolveTypeToTagDecl(QualType(Q, 0)))
                      : nullptr;
      llvm::SmallPtrSet<const CXXRecordDecl *, 8> Seen;
      auto Find = [&](auto &&Self, const CXXRecordDecl *Record) -> void {
        if (!Record || !(Record = Record->getDefinition()) ||
            !Seen.insert(Record).second)
          return;
        for (auto *D : Record->lookup(DN->getIdentifier()))
          if (auto *Alias = dyn_cast<TypedefNameDecl>(D))
            RD = dyn_cast_or_null<CXXRecordDecl>(
                H->resolveTypeToTagDecl(Alias->getUnderlyingType()));
        if (!RD)
          for (auto &B : Record->bases())
            Self(Self, dyn_cast_or_null<CXXRecordDecl>(
                           H->resolveTypeToTagDecl(B.getType())));
      };
      Find(Find, Owner);
    }
  }
  if (!RD && Object->isDependentType()) {
    // A default argument may itself be forward declared, e.g. the parse
    // context in a formatter included without the full formatting header.
    llvm::SmallPtrSet<const CXXRecordDecl *, 4> Defaults;
    QualType Argument = Object;
    if (auto *Spec = Object->getAs<TemplateSpecializationType>())
      if (auto *Alias = Spec->getTemplateName().getAsTemplateDecl();
          Alias && Alias->isInStdNamespace() && Alias->getIdentifier() &&
          Alias->getName() == "_Identity_t" &&
          Spec->template_arguments().size() == 1 &&
          Spec->template_arguments().front().getKind() == TemplateArgument::Type)
        Argument = Spec->template_arguments().front().getAsType();
    rememberDefaultTypes(
        Node, Argument,
        [&](QualType T) {
          if (auto *R = dyn_cast_or_null<CXXRecordDecl>(
                  AST.getHeuristicResolver()->resolveTypeToTagDecl(T)))
            Defaults.insert(R->getCanonicalDecl());
        },
        nullptr);
    if (Defaults.size() == 1)
      RD = *Defaults.begin();
  }
  if (!RD || !RD->getIdentifier() ||
      (!SM.isInSystemHeader(RD->getLocation()) &&
       !SM.isWrittenInMainFile(RD->getLocation())))
    return {};
  auto Scope = RD->getQualifiedNameAsString();
  if (!StringRef(Scope).starts_with("std::") ||
      !StringRef(Scope).ends_with(RD->getName()))
    return {};
  Scope.resize(Scope.size() - RD->getName().size());
  if (RD->hasDefinition()) {
    // An internal header may declare a template member and defer the
    // out-of-line definition to its public standard header.
    auto *ID = AST.getPreprocessor().getIdentifierInfo(Word.Text);
    auto Lookup = RD->getDefinition()->lookup(ID);
    if (!Lookup.isSingleResult() ||
        !isa<FunctionTemplateDecl>(*Lookup.begin()) ||
        !SM.isWrittenInMainFile(RD->getLocation()) ||
        !llvm::sys::path::filename(AST.tuPath()).starts_with("__"))
      return {};
  }
  if (!tooling::stdlib::Symbol::named(Scope, RD->getName()))
    return {};
  if (!AST.SDKBindings)
    AST.SDKBindings = std::make_unique<HeaderBindings>();
  auto [It, Added] =
      AST.SDKBindings->ForwardDeclarations.try_emplace(RD->getQualifiedNameAsString());
  if (Added)
    It->second = providerMethods(AST, Inputs, RD->getName(), {}, Scope);
  auto Found = It->second.find(Word.Text.str());
  if (Found == It->second.end())
    return {};
  std::vector<LocatedSymbol> Result;
  // With zero arguments a plain const accessor loses to its mutable
  // counterpart for a mutable object, even across a provider boundary.
  const bool Mutable = !Call->getNumArgs() && !Object.isConstQualified() &&
      llvm::any_of(Found->second, [](const auto &M) {
        return !M.Const && !M.MaxArgs;
      });
  for (auto &M : Found->second)
    if (M.MinArgs <= Call->getNumArgs() && Call->getNumArgs() <= M.MaxArgs &&
        (!Object.isConstQualified() || M.Const) && !(Mutable && M.Const))
      Result.push_back(M.Symbol);
  return Result;
}

// <tchar.h> defines object-like aliases for the narrow and wide CRT APIs.
// Their target macros are provided separately by the file and directory
// headers. Use the same preprocessing options to select the ABI, and only
// accept replacements spelled in this SDK's own headers.
static HeaderBindings crtMacroAliases(ParsedAST &AST,
                                      const ParseInputs &Inputs) {
  HeaderBindings Result;
  auto Dir = llvm::sys::path::parent_path(AST.tuPath());
  auto &SM = AST.getSourceManager();
  auto &FM = SM.getFileManager();
  auto Root = FM.getOptionalDirectoryRef(Dir);
  if (!Root || !systemHeader(AST))
    return Result;
  ParseInputs Context;
  Context.TFS = Inputs.TFS;
  Context.CompileCommand = Inputs.CompileCommand;
  IgnoreDiagnostics Diags;
  auto CI = buildCompilerInvocation(Context, Diags);
  if (!CI || CI->getFrontendOpts().Inputs.size() != 1)
    return Result;
  auto &Main = CI->getFrontendOpts().Inputs.front();
  Main =
      FrontendInputFile((AST.tuPath() + ".clangd-crt").str(), Main.getKind());
  auto Buf = llvm::MemoryBuffer::getMemBuffer(
      "#include \"io.h\"\n#include \"direct.h\"\n", Main.getFile());
  auto Clang = prepareCompilerInstance(
      std::move(CI), nullptr, std::move(Buf),
      Context.TFS->view(Context.CompileCommand.Directory), Diags);
  PreprocessOnlyAction Action;
  if (!Clang || !Action.BeginSourceFile(*Clang, Main))
    return Result;
  if (auto Err = Action.Execute()) {
    llvm::consumeError(std::move(Err));
  } else {
    auto &PP = Clang->getPreprocessor();
    auto &Source = Clang->getSourceManager();
    auto &Original = AST.getPreprocessor();
    for (auto &Macro : Original.macros()) {
      auto *MI = Original.getMacroDefinition(Macro.first).getMacroInfo();
      if (!MI || MI->isFunctionLike() || MI->getNumTokens() != 1 ||
          !SM.isWrittenInMainFile(MI->getDefinitionLoc()))
        continue;
      const auto &Tok = MI->tokens().front();
      if (!Tok.is(tok::identifier) || !Tok.getIdentifierInfo())
        continue;
      auto Name = Tok.getIdentifierInfo()->getName();
      if (Original.isMacroDefined(Name))
        continue;
      auto *Target =
          PP.getMacroDefinition(PP.getIdentifierInfo(Name)).getMacroInfo();
      if (!Target || Target->isBuiltinMacro())
        continue;
      auto Loc = Target->getDefinitionLoc();
      auto File = Source.getFileEntryRefForID(Source.getFileID(Loc));
      if (!File || FM.getOptionalDirectoryRef(
                       llvm::sys::path::parent_path(File->getName())) != Root)
        continue;
      auto Path = getCanonicalPath(*File, Source.getFileManager());
      if (!Path)
        continue;
      auto R =
          halfOpenToRange(Source, CharSourceRange::getCharRange(
                                      Loc, Loc.getLocWithOffset(Name.size())));
      Location L{URIForFile::canonicalize(*Path, AST.tuPath()), R};
      auto Span = halfOpenToRange(
          SM, CharSourceRange::getCharRange(
                  Tok.getLocation(),
                  Tok.getLocation().getLocWithOffset(Tok.getLength())));
      Result.References[Span.start] = {
          Span, {{Name.str(), L, L, getSymbolID(Name, Target, Source)}}};
    }
  }
  Action.EndSourceFile();
  return Result;
}

// A standalone standard header has no callers. Instantiate representative
// operations in a scratch TU. The ordinary examples supply bindings on
// the original tokens. Separate requirements provide possible member
// implementations where successful constraints leave no substituted body.
// The header and operation gates avoid parsing a TU for unrelated queries.
static StringRef exampleSource(StringRef Header, StringRef Name) {
  auto Is = [&](std::initializer_list<StringRef> Names) {
    return llvm::is_contained(Names, Name);
  };
  if (Header == "eh.h" && Name == "type_info")
    return "#include <typeinfo>\n#include <eh.h>\n";
  // A ParsedAST shares one set of example bindings. All operations for a
  // given header must instantiate the same TU regardless of request order.
  if ((Header == "xstring" &&
       Is({"assign", "insert", "swap", "append", "replace"})) ||
      (Header == "sstream" && Name == "assign") ||
      (Header == "filesystem" && Is({"assign", "_Unwrapped"})))
    return R"cpp(
#include <string>
#include <sstream>
#include <filesystem>
#include <memory_resource>
static void examples(std::string& a, std::string& b, std::string_view v,
                     std::stringstream& s, std::filesystem::path& p,
                     std::pmr::string& x, std::pmr::string& y) {
  a = v; a = "x"; a = {'x'}; a.assign({'a'}); a.insert(a.begin(), {'t'});
  a.assign(v, 0, 1); a.insert(0, v, 0, 1);
  a.insert(a.begin(), 'y'); a.insert(a.begin(), 1, 'y');
  (void)(a + std::move(b)); (void)("ab" + std::move(b));
  (void)('c' + std::move(b));
  x = std::move(y);
  a.swap(b);
  std::pmr::string z(std::move(x), y.get_allocator());
  (void)s.str(); (void)s.str(std::allocator<char>{}); (void)std::move(s).str();
  auto iter = p.begin(); ++iter; --iter;
  // Exercise the rvalue overload as well as the const iterator wrapper.
  (void)std::move(iter)._Unwrapped();
}
static void text(std::string a, std::string b, std::string_view v) {
  a += {'a'}; a.append({'x'}); a.append(v); a.append(v,0,1);
  a += v; a += b; a += "s"; a.append(b); a.append(b,0,1); a.append("x");
  a.operator+=<std::string>(b);
  a.replace<std::string>(a.begin(),a.end(),b);
  a.replace(a.begin(),a.end(),{'c'}); a.replace(a.begin(),a.end(),b);
  a.replace(a.begin(),a.end(),"x"); a.replace(a.begin(),a.end(),2,'x');
  a.replace(a.begin(),a.end(),"x",1); a.replace(a.begin(),a.end(),v);
  a.replace(0,1,v); a.replace(0,1,v,0,1); a.replace(0,1,b); a.resize(4);
  (void)(a+b); (void)(std::move(a)+b); (void)(std::move(a)+"c");
}
)cpp";
  if ((Header == "chrono" && Is({"abs", "begin", "end"})) ||
      (Header == "__msvc_chrono.hpp" && Name == "rep"))
    return R"cpp(
#include <chrono>
#include <format>
static void examples(std::chrono::seconds s) {
  (void)std::format("{:%j}", s);
  (void)std::chrono::floor<std::chrono::minutes>(s);
  (void)std::chrono::locate_zone("UTC");
}
)cpp";
  if ((Header == "xlocnum" || Header == "xlocmon" || Header == "xlocbuf") &&
      Is({"assign", "insert", "append"}))
    return R"cpp(
#include <locale>
#include <codecvt>
template class std::num_put<char>;
template class std::money_put<char>;
template class std::wbuffer_convert<std::codecvt_utf8<wchar_t>>;
template class std::wstring_convert<std::codecvt_utf8<wchar_t>>;
)cpp";
  if (Name == "swap" && (Header == "xtree" || Header == "list" ||
                         Header == "deque"))
    return R"cpp(
#include <set>
#include <list>
#include <deque>
static void examples(std::set<int>& a, std::list<int>& b, std::deque<int>& c) {
  std::set<int> d; a.swap(d); a.erase(a.begin());
  std::list<int> e; b.swap(e);
  std::deque<int> f; c.swap(f);
}
)cpp";
  if (Name == "swap" && Header == "complex")
    return R"cpp(
#include <complex>
static void examples(std::complex<double> v) { (void)std::log(v); (void)std::sqrt(v); }
)cpp";
  if (Name == "swap" && (Header == "ios" || Header == "__msvc_filebuf.hpp"))
    return R"cpp(
#include <fstream>
static void examples(std::fstream& a, std::fstream& b) { a.swap(b); }
)cpp";
  if (Header == "queue" && Name == "insert")
    return R"cpp(
#include <queue>
#include <deque>
template<class T, class C> static void examples(T* first, T* last, C& v) {
  using Q = std::priority_queue<T, C>;
  std::allocator<T> alloc;
  Q a(first, last, {}, v), b(first, last, {}, std::move(v));
  Q c(first, last, {}, v, alloc), d(first, last, {}, std::move(v), alloc);
}
template void examples(int*, int*, std::vector<int>&);
template void examples(bool*, bool*, std::vector<bool>&);
template void examples(int*, int*, std::deque<int>&);
)cpp";
  if (Header.equals_insensitive("ppltasks.h") &&
      Is({"swap", "insert", "_M_completed", "_M_numTasks", "_M_vector",
          "_Resize", "_GetImpl", "_AsyncKind"}))
    return R"cpp(
#include <ppltasks.h>
static void examples() {
  using namespace concurrency;
  std::vector<task<std::vector<int>>> a;
  std::vector<task<std::vector<bool>>> b;
  std::vector<task<void>> empty;
  std::vector<task<int>> values;
  (void)when_all(a.begin(), a.end());
  (void)when_all(b.begin(), b.end());
  (void)when_all(empty.begin(), empty.end());
  (void)when_all(values.begin(), values.end());
  (void)task<int>{}.then([](int) {});
  (void)task<int>{}.then([](int i) { return i; });
  (void)(task<int>{} && task<std::vector<int>>{});
  (void)(task<bool>{} && task<std::vector<bool>>{});
}
)cpp";
  // The same integer helper template dispatches to different specializations
  // for each width, signedness and error policy. Let Sema select the method
  // from the public operation, including the non-throwing free functions.
  if (Header.equals_insensitive("safeint.h") &&
      Is({"Cast", "Subtract", "Addition", "Multiply", "Divide", "Modulus"}))
    return R"cpp(
#include <safeint.h>
namespace {
using namespace msl::utilities;
template<class T, class U> void integers(T x, U y) {
  T result{};
  SafeCast(y, result); SafeSubtract(x, y, result);
  SafeInt<T> a(y), b(x);
  SafeInt<U> c(y);
  a = c;
  (void)static_cast<U>(a);
  (void)(a % b); (void)(a * b); (void)(a / b); (void)(a + b);
  (void)(a - b); (void)(a - y); (void)(y - a);
  a *= b; a /= b; a += b; a -= b; a -= y; a -= c; x -= c;
}
template<class T,class... U> void row() { (integers(T{2}, U{1}), ...); }
template<class... T> void matrix() { (row<T,T...>(), ...); }
void instantiate() {
  matrix<char,signed char,unsigned char,wchar_t,short,unsigned short,
         int,unsigned,long,unsigned long,long long,unsigned long long>();
  // SafeInt<bool> is ill-formed, but the free conversion API admits bool
  // as either the input or the destination.
  int number{};
  bool flag{};
  SafeCast(flag, number);
  SafeCast(number, flag);
}
}
)cpp";
  if (Header.equals_insensitive("safeint_internal.h") &&
      Is({"Cast", "Abs", "SafeIntOnOverflow", "SafeIntOnDivZero"}))
    return R"cpp(
#include <safeint.h>
namespace {
using namespace msl::utilities;
template<class T, class U> void arithmetic(T x, U y) {
  T result{};
  SafeCast(y, result);
  SafeAdd(x, y, result);
  SafeSubtract(x, y, result);
  SafeMultiply(x, y, result);
  SafeDivide(x, y, result);
  SafeModulus(x, y, result);
  SafeInt<T> a(x);
  a += y; a -= y; a *= y; a /= y; a %= y;
  (void)(y - a);
  (void)static_cast<U>(a);
  if constexpr (T(-1) < T(0)) (void)-a;
}
template<class T, class... U> void row() {
  (arithmetic(T{2}, U{1}), ...);
}
template<class... T> void matrix() { (row<T, T...>(), ...); }
void instantiate() {
  matrix<signed char, unsigned char, short, unsigned short,
         int, unsigned, long long, unsigned long long>();
}
}
)cpp";
  if (Header == "xutility" &&
      Is({"begin", "end", "rbegin", "rend", "data", "size", "empty",
          "_Verify_range", "_Seek_to"}))
    return R"cpp(
#include <vector>
#include <list>
#include <string_view>
#include <array>
#include <string>
#include <algorithm>
#include <iterator>
#include <deque>
#include <map>
#include <unordered_set>
template<class R> static void range_access(R& r) {
  (void)std::ranges::begin(r); (void)std::ranges::end(r);
  (void)std::ranges::size(r);
  if constexpr (std::ranges::contiguous_range<R>)
    (void)std::ranges::data(r);
}
static void examples(std::vector<int>& v, const std::vector<int>& c,
                     std::string_view s, std::list<int>& l) {
  std::begin(v); std::end(v); std::begin(c); std::end(c);
  std::rbegin(v); std::rend(v); std::rbegin(c); std::rend(c);
  std::size(c); std::ssize(c); std::data(v); std::data(c); std::empty(c);
  std::ranges::begin(v); std::ranges::end(v); std::ranges::empty(v);
  std::ranges::rbegin(v); std::ranges::rend(v); std::ranges::data(v);
  std::string text;
  std::array<int, 2> a;
  std::deque<int> q;
  std::map<int, int> m;
  std::unordered_set<int> u;
  range_access(q); range_access(m); range_access(u); range_access(v);
  range_access(l); range_access(s); range_access(text);
  range_access(std::as_const(text)); range_access(std::as_const(a));
  range_access(a);
  std::ranges::size(s); std::ranges::find(v, 0); std::ranges::unique(v);
  std::find(v.begin(), v.end(), 0); std::find(s.begin(), s.end(), ' ');
  std::find(l.rbegin(), l.rend(), 0); std::find(v.rbegin(),v.rend(),0);
  std::find(std::move_iterator{l.begin()}, std::move_iterator{l.end()}, 0);
  std::ranges::find_if(v, [](int n){return n > 0;});
  std::_Adl_verify_range(l.begin(), l.end());
  std::_Adl_verify_range(v.rbegin(), v.rend());
  std::_Adl_verify_range(std::move_iterator(l.begin()), std::move_iterator(l.end()));
  std::_Adl_verify_range(std::move_iterator(l.begin()), std::move_sentinel(l.end()));
  std::ranges::_Rewrap_iterator(v, v.data());
  auto it = std::counted_iterator(l.begin(), 1);
  std::_Adl_verify_range(std::reverse_iterator(it),std::reverse_iterator(it));
  std::_Adl_verify_range(std::move_iterator(it),std::move_iterator(it));
  std::_Adl_verify_range(std::move_iterator(it),std::move_sentinel(it));
}
static void requirements(std::vector<int>& v) {
  v.empty(); v.rbegin(); v.rend();
}
)cpp";
  if (Header == "iterator" &&
      Is({"insert", "push_front", "push_back", "_Verify_range"}))
    return R"cpp(
#include <iterator>
#include <algorithm>
#include <list>
#include <forward_list>
#include <string>
#include <format>
static void examples(std::list<int>& l, std::forward_list<int>& f,
                     std::string& s, int n, char ch) {
  std::back_inserter(s) = ch; std::back_inserter(s) = char{};
#ifdef __cpp_lib_format_ranges
  (void)std::format("{}", l);
#endif
  std::front_inserter(l) = n; std::front_inserter(l) = 0;
  std::front_inserter(f) = n; std::front_inserter(f) = 0;
  std::inserter(l, l.end()) = n; std::inserter(l, l.end()) = 0;
  auto i = std::counted_iterator(l.begin(), 1);
  std::find(i, i, 0); std::_Adl_verify_range(i,i);
  auto p = std::counted_iterator(&n,1);
  auto q = std::counted_iterator(p,1);
  std::_Adl_verify_range(q,q);
}
)cpp";
  if (Header == "algorithm" && Name == "begin")
    return R"cpp(
#include <algorithm>
static void examples(int* first, int* last) {
  std::ranges::sort(first, last);
}
)cpp";
  if (Header == "ranges" && Is({"begin", "end", "size", "base", "_Val", "_Value"}))
    return R"cpp(
#include <ranges>
#include <vector>
#include <list>
static void examples(std::list<int>& l, std::vector<int>& v) {
  std::views::reverse(std::ranges::subrange(l.rbegin(), l.rend()));
  std::views::reverse(std::ranges::subrange(v.rbegin(), v.rend()));
  auto r = v | std::views::transform([](int n){return std::vector<int>{n};});
  auto j = r | std::views::join; auto i = j.begin(); ++i;
  auto w = r | std::views::join_with(0); auto k = w.begin(); ++k;
  std::views::zip(v,l).begin();
  std::views::zip(v,v).end();
#ifdef __cpp_lib_ranges_chunk_by
  auto groups = v | std::views::chunk_by(std::less<>{});
  auto last = groups.end();
  --last;
#endif
#ifdef __cpp_lib_ranges_zip
  auto adjacent = v | std::views::adjacent_transform<2>(std::plus<>{});
  (void)std::move(adjacent).base();
#endif
#ifdef __cpp_lib_ranges_repeat
  std::views::repeat(1) | std::views::take(2);
  std::views::repeat(1, 3) | std::views::take(2);
  std::views::repeat(1, 3) | std::views::drop(2);
#endif
}
)cpp";
  if (((Header == "flat_set" || Header == "flat_map" || Header == "vector") &&
       Is({"begin", "end", "empty", "clear", "deallocate", "size", "erase",
           "insert"})) ||
      (Header == "vector" && Is({"assign", "swap", "_Unchecked_begin",
                                  "_Unchecked_end"})))
    return R"cpp(
#include <flat_set>
#include <flat_map>
#include <deque>
#include <unordered_map>
#include <execution>
#include <numeric>
struct compare : std::less<int> {
  friend void swap(compare&, compare&) noexcept(false) {}
};
static void examples(std::deque<int> a) {
  std::vector<int> values;
  (void)(values == values);
  bool bits[2]{};
  std::vector<bool> flags(bits, bits + 2), init{true, false};
  (void)(flags == init);
  flags = {true};
  flags.assign({true});
  flags.assign(bits, bits + 2);
  flags.insert(flags.begin(), {true, false});
  flags.emplace(flags.end(), true);
  flags.push_back(false);
  std::flat_set<int, compare> first_set, second_set;
  first_set.swap(second_set);
  std::unordered_map<int,int> first, second(first);
  std::exclusive_scan(std::execution::par, a.begin(), a.end(), a.begin(), 0);
  std::sort(std::execution::par, a.begin(), a.end());
  std::flat_set<int,std::less<int>,std::deque<int>> s(a);
  std::flat_set<int> v;
  flags.swap(init);
  (void)(v == v); (void)(v <=> v);
  (void)(s == s); (void)(s <=> s);
  v.insert(a.begin(), a.end());
  s.insert(a.begin(), a.end());
  std::flat_map<int,int,std::less<int>,std::deque<int>,std::deque<int>> m(a,a);
  std::erase_if(m, [](auto){return false;});
  std::vector<int> values;
  std::flat_map<int, int> ordered(values, values);
  std::erase_if(ordered, [](auto){return false;});
  (void)ordered.find(0);
  (void)std::as_const(ordered).find(0);
}
static void requirements(std::deque<int>& c) { c.end(); }
)cpp";
  if (Header == "random" && Is({"seed", "abs", "assign"}))
    return R"cpp(
#include <random>
static void examples(std::discard_block_engine<std::minstd_rand,4,2>& a,
                     std::independent_bits_engine<std::minstd_rand,8,unsigned>& b,
                     std::seed_seq& seq) {
  a.seed(1); a.seed(seq); b.seed(1); b.seed(seq);
}
template<class T> void distributions(std::mt19937& e) {
  auto weight = [](T x) { return x; };
  std::piecewise_constant_distribution<T> c({0,1,2}, weight);
  std::piecewise_linear_distribution<T> l({0,1,2}, weight);
  (void)std::normal_distribution<T>{}(e);
}
template void distributions<float>(std::mt19937&);
template void distributions<double>(std::mt19937&);
template void distributions<long double>(std::mt19937&);
)cpp";
  if (Header == "atomic" &&
      Is({"fetch_add", "fetch_sub", "_Storage", "load"}))
    return R"cpp(
#include <atomic>
template<class T> void add(std::atomic<T>* p) {
  std::atomic_fetch_add(p, 1);
  std::atomic_fetch_add_explicit(p, 1, std::memory_order_relaxed);
  if constexpr (std::is_integral_v<T>) {
    p->fetch_sub(1);
    p->fetch_sub(1, std::memory_order_relaxed);
    *p -= 1;
    volatile std::atomic<T>& v = *p;
    v.fetch_sub(1);
    v.fetch_sub(1, std::memory_order_relaxed);
    v -= 1;
  }
}
static void pointer(std::atomic<int*>& p, volatile std::atomic<int*>& v) {
  p++; p--; ++p; --p; p += 2; p -= 2;
  v++; v--; ++v; --v; v += 2; v -= 2;
  v.fetch_add(1);
  v.fetch_add(1, std::memory_order_relaxed);
  p.fetch_sub(1);
  p.fetch_sub(1, std::memory_order_relaxed);
  v.fetch_sub(1);
  v.fetch_sub(1, std::memory_order_relaxed);
}
template void add<char>(std::atomic<char>*);
template void add<short>(std::atomic<short>*);
template void add<int>(std::atomic<int>*);
template void add<long long>(std::atomic<long long>*);
template void add<float>(std::atomic<float>*);
template void add<double>(std::atomic<double>*);
template void add<long double>(std::atomic<long double>*);
template void add<int*>(std::atomic<int*>*);
static void wait_and_increment(std::atomic<char>& a, std::atomic<short>& b,
                               std::atomic<int>& c, std::atomic<long long>& d) {
  a.wait(0); b.wait(0); c.wait(0); d.wait(0);
  d++;
}
)cpp";
  // A bucket stores list iterators in a vector. Walking these public
  // operations lets Sema follow the allocator's rebound types all the way
  // through subscripts, dependent aliases and member access.
  if ((Header == "xhash" && Is({"_Ptr", "_Myfirst", "_Next", "_Mysize", "swap"})) ||
      (Header == "unordered_map" && Name == "_Mypair"))
    return R"cpp(
#include <unordered_map>
static void buckets(std::unordered_map<int, int>& m,
                    std::unordered_multimap<int, int>& many) {
  const auto& c = m;
  (void)m.bucket_size(0);
  (void)m.begin(0); (void)m.end(0);
  (void)c.begin(0); (void)c.end(0);
  (void)c.cbegin(0); (void)c.cend(0);
  (void)m.hash_function(); (void)m.key_eq();
  (void)many.hash_function(); (void)many.key_eq();
  m.emplace(0, 0); m.merge(many); m.rehash(42);
  (void)m.find(0); (void)many.find(0); (void)many.equal_range(0);
  (void)(many == many);
  m.erase(m.begin(), m.end()); m.clear();
  m.emplace(0, 0); m.erase(0); m.merge(many);
  std::unordered_map<int,int> copy(m); m.merge(copy);
  m.swap(copy);
}
)cpp";
  if ((Header == "mutex" || Header == "condition_variable") &&
      Is({"lock", "try_lock", "unlock"}))
    return R"cpp(
#include <shared_mutex>
#include <condition_variable>
static void examples(std::shared_mutex& m, std::condition_variable_any& cv,
                     std::shared_lock<std::shared_mutex>& lock) {
  std::scoped_lock guard(m); cv.wait(lock);
}
static void coordinated(std::mutex& m, std::recursive_mutex& r,
                        std::timed_mutex& t, std::recursive_timed_mutex& rt,
                        std::shared_mutex& s, std::shared_timed_mutex& st,
                        std::unique_lock<std::mutex>& u) {
  std::lock(m, r, t, rt, s, st, u);
}
)cpp";
  if (Header == "execution" &&
      Is({"_Team", "_Process_chunk", "_Get_result", "_Complete", "fetch_add",
          "compare_exchange_weak", "clear"}))
    return R"cpp(
#include <execution>
#include <numeric>
#include <algorithm>
#include <list>
#include <deque>
#include <forward_list>
// The parallel algorithms use different result storage for pointers and
// non-contiguous iterators. Exercise both without running the algorithms.
struct Forward {
  using iterator_category = std::forward_iterator_tag;
  using value_type = int;
  using pointer = int*;
  using reference = int&;
  using difference_type = std::ptrdiff_t;
  int* p;
  int& operator*() const { return *p; }
  Forward& operator++() { ++p; return *this; }
  Forward operator++(int) { auto t = *this; ++*this; return t; }
  bool operator==(const Forward&) const = default;
  int* _Unwrapped() const noexcept { return p; }
  void _Seek_to(int* i) noexcept { p = i; }
};
template<class I> void search(I a, I b) {
  auto p = std::execution::par;
  (void)std::find(p,a,b,0);
  (void)std::find_end(p,a,b,a,b);
  (void)std::adjacent_find(p,a,b);
  (void)std::mismatch(p,a,b,a,b);
  (void)std::search(p,a,b,a,b);
  (void)std::search_n(p,a,b,2,0);
  (void)std::is_sorted_until(p,a,b);
}
static void examples(int *a, int *b) {
  std::exclusive_scan(std::execution::par, a, b, a, 0);
  std::inclusive_scan(std::execution::par, a, b, a);
  // Also cover the non-reusable destination buffer, which must expose
  // contiguous storage for the intermediate results.
  auto p = std::execution::par;
  long long* out = nullptr;
  auto f = [](int n) { return n + 1; };
  std::exclusive_scan(p, a, b, out, 0);
  std::inclusive_scan(p, a, b, out, std::plus<>{}, 0);
  std::transform_exclusive_scan(p, a, b, out, 0, std::plus<>{}, f);
  std::transform_inclusive_scan(p, a, b, out, std::plus<>{}, f, 0);
  std::for_each(std::execution::par, a, b, [](int& x){++x;});
  std::find(std::execution::par, a, b, 0);
  std::find_end(std::execution::par, a, b, a, b);
  std::count(std::execution::par, a, b, 0);
  auto pred = [](int x) { return x > 0; };
  std::list<int> l;
  std::deque<int> d;
  std::forward_list<int> fl;
  search(a,b); search(l.begin(),l.end());
  // mismatch can derive the first position from the second when only
  // the second random access iterator supports lock-free atomic storage.
  (void)std::mismatch(p,d.begin(),d.end(),a,b);
  (void)std::find_end(p,fl.begin(),fl.end(),a,b);
  // Forward dispatch tests the original category, but selects the result
  // storage from the unwrapped iterator, which may be a pointer.
  (void)std::find_end(p,Forward{a},Forward{b},a,b);
  (void)std::all_of(p,a,b,pred);
  (void)std::equal(p,a,b,a);
  std::transform(p,a,b,a,f);
  std::transform(p,a,b,a,a,std::plus<>{});
  (void)std::remove_if(p,a,b,pred);
  std::stable_sort(p,a,b);
  (void)std::is_partitioned(p,a,b,pred);
  (void)std::is_heap_until(p,a,b);
  (void)std::is_heap_until(p,d.begin(),d.end());
  (void)std::partition(p,a,b,pred);
  (void)std::set_difference(p,a,b,a,b,a);
  std::adjacent_difference(p,a,b,a);
}
)cpp";
  if (Header == "format" &&
      Is({"_Fmt_write", "_On_text", "_On_replacement_field", "_On_format_specs",
          "_On_width", "_On_fill", "_On_align", "_On_precision", "_Width",
          "_Alignment", "_Fill", "_Fill_length"}))
    return R"cpp(
#include <format>
#include <chrono>
#include <vector>
#include <tuple>
static void examples() {
  int i = 0;
  (void)std::format("{:d} {:f} {:c} {:s} {:s} {:p} {:s}", i, 1.5, 'a', true,
                    std::string("a"), static_cast<void*>(nullptr), "b");
  (void)std::vformat("{}", std::make_format_args(i));
  (void)std::format("{} {} {}", std::chrono::seconds(1), std::vector<int>{},
                    std::tuple<int,int>{});
}
#ifdef _MSVC_STL_VERSION
static void requirements(std::_Format_checker<char,int>& compile,
                         std::_Format_handler<char>& runtime, const char* p) {
  compile._On_text(p,p); runtime._On_text(p,p);
}
#endif
)cpp";
  if ((Header == "__msvc_string_view.hpp" && Name == "compare") ||
      (Header == "__msvc_ostream.hpp" && Name == "put"))
    return R"cpp(
#include <string>
#include <sstream>
static void examples(std::string a, std::string_view v) {
  (void)(v <=> v); (void)(v == v); (void)a.compare(v);
  std::ostringstream os;
  os << short{} << static_cast<unsigned short>(0) << 1 << 1u << 1L << 1UL
     << 1LL << 1ULL << true << 1.f << 2.0 << 3.0L << static_cast<void*>(nullptr);
}
)cpp";
  if ((Header == "memory" && Is({"_Value", "load", "store", "get", "reset",
                                  "_Set_ptr_rep_and_enable_shared"})) ||
      ((Header == "xmemory" || Header == "memory") &&
       Is({"_Storage", "_Get_ptr", "allocate", "deallocate", "_Tidy",
           "_Tidy_deallocate",
           "max_size", "construct", "select_on_container_copy_construction"})))
    return R"cpp(
#include <memory_resource>
#include <scoped_allocator>
#include <memory>
#include <deque>
#include <vector>
#include <sstream>
#include <chrono>
#include <list>
#include <valarray>
template<class P> void ops(std::atomic<P>& a, P p) {
  a.store(p); (void)a.load(); a.exchange(p);
  a.compare_exchange_strong(p, P{});
}
template void ops(std::atomic<std::shared_ptr<int>>&, std::shared_ptr<int>);
template void ops(std::atomic<std::weak_ptr<int>>&, std::weak_ptr<int>);
static void examples(std::pmr::polymorphic_allocator<int> a) {
  std::valarray<int> values(4);
  std::vector<int> v(4);
  std::ostringstream os;
  os << 1.0;
  std::list<char> chars;
  std::string text(chars.begin(), chars.end());
  using traits = std::allocator_traits<decltype(a)>;
  auto p = traits::allocate(a, 1);
  traits::construct(a, p, 1);
  traits::destroy(a, p);
  traits::deallocate(a, p, 1);
  (void)traits::select_on_container_copy_construction(a);
  std::allocate_shared<int>(a); std::allocate_shared<int[]>(a, 3);
  std::make_shared<int>(); std::make_shared<int[3]>();
  std::make_shared_for_overwrite<int[3]>();
  std::allocate_shared<int[3]>(a); std::allocate_shared<int[3]>(a,1);
  std::allocate_shared_for_overwrite<int[3]>(a);
  std::allocate_shared_for_overwrite<int>(a);
  std::allocate_shared_for_overwrite<int[]>(a, 2);
  std::unique_ptr<int> u; std::out_ptr(u); std::inout_ptr(u);
  std::unique_ptr<int[]> src;
#if defined(__cpp_lib_out_ptr)
  std::out_ptr(src); std::inout_ptr(src);
  std::shared_ptr<int> shared;
  std::out_ptr(shared, std::default_delete<int>{});
  std::out_ptr(shared, std::default_delete<int>{}, std::allocator<int>{});
#endif
  std::unique_ptr<const int[]> dst;
  dst = std::move(src);
  // A deleter may select a different pointer type even for the same array.
  // Keep both legal reset paths when projecting the same-type assignment.
  std::unique_ptr<int[]> other;
  src = std::move(other); src.reset(nullptr);
  struct D { using pointer = std::nullptr_t; void operator()(pointer) const {} };
  std::unique_ptr<int[], D> a1, a2;
  a1 = std::move(a2); a1.reset(nullptr);
  using A = std::scoped_allocator_adaptor<std::allocator<int>>;
  std::allocator_traits<A>::max_size(A{});
  std::deque<int> d(3, 0);
}
static void requirements(std::unique_ptr<int>& u,
    std::unique_ptr<int[]>& array,
    const std::scoped_allocator_adaptor<std::allocator<int>>& a) {
  u.reset(static_cast<int*>(nullptr));
  array.reset(static_cast<int*>(nullptr));
  a.max_size();
}
static void requirements(const std::unique_ptr<int>& p,
                         const std::unique_ptr<int[]>& q) {
  (void)p.get(); (void)q.get();
}
)cpp";
  if (Header == "__msvc_ranges_to.hpp" && Is({"max_size", "emplace", "insert"}))
    return R"cpp(
#include <ranges>
#include <vector>
#include <deque>
static void requirements(std::vector<int>& v, std::deque<int>& d) {
  v.max_size(); d.emplace(d.end(), 0); d.insert(d.end(), 0);
}
)cpp";
  if (Header == "__msvc_ranges_tuple_formatter.hpp" && Is({"parse", "format", "insert"}))
    return R"cpp(
#include <format>
#include <chrono>
#include <vector>
static void requirements(std::formatter<std::chrono::year>& f,
                         std::format_context& c, std::format_parse_context& p) {
  f.parse(p); f.format(std::chrono::year(2020), c);
}
static void examples(std::chrono::year& y, std::string& s) {
  std::make_format_args(y);
  std::format_to(std::back_inserter(s), "{}", 1);
  std::vector<char> v;
  std::vector<bool> bits;
  std::format_to(std::back_inserter(v), "{}", 1);
  std::format_to(std::back_inserter(bits), "{}", 1);
}
)cpp";
  if (Header == "pplinterface.h" && Name == "fetch_add")
    return R"cpp(
#include <pplinterface.h>
static void examples(std::atomic<long long>& n) {
  Concurrency::details::atomic_increment(n);
  Concurrency::details::atomic_add(n, 1LL);
}
)cpp";
  if (Header == "barrier" && Name == "fetch_sub")
    return R"cpp(
#include <barrier>
static void arrive(std::barrier<>& b) {
  (void)b.arrive(); b.arrive_and_drop(); b.arrive_and_wait();
}
)cpp";
  if (Header == "stop_token" && Name == "fetch_add")
    return R"cpp(
#include <stop_token>
static void examples(std::stop_token& t) { std::stop_callback c(t, []{}); }
)cpp";
  if (Header == "regex" && Is({"allocate", "deallocate", "clear", "assign", "_Seek_to",
                               "_First", "_Last", "_Allocated", "_Begin",
                               "_End", "_Next", "_Pos"}))
    return R"cpp(
#include <regex>
static void examples(const std::string& s) {
  std::regex re("a+"); std::smatch m; std::regex_search(s, m, re);
}
)cpp";
  if (Header == "stacktrace" && Is({"out", "swap"}))
    return R"cpp(
#include <stacktrace>
#include <format>
static void examples(std::format_context& c, std::stacktrace& s) {
  std::formatter<std::stacktrace>{}.format(s,c);
  std::stacktrace other; s.swap(other);
}
)cpp";
  if (Header == "xnode_handle.h" && Name == "_Myval")
    return R"cpp(
#include <set>
#include <unordered_set>
static void examples(std::set<int>& s, std::unordered_set<int>& u) {
  s.extract(0); u.extract(0);
}
)cpp";
  if (Header == "optional" && Is({"_Value", "_Has_value", "reset"}))
    return R"cpp(
#include <optional>
#include <string>
template<class T> static void access(std::optional<T>& o) {
  (void)*o; (void)*std::as_const(o); (void)o.has_value();
  (void)o.value(); (void)std::move(o).value();
  (void)std::move(o).value_or(T{});
  o.emplace(); o = T{}; o.reset();
  std::optional<T> source;
  o = source; o = std::move(source);
}
// For a scalar T, operator=(T) may instead convert to optional<T>.
// A trivial class exercises _Assign in the trivial storage as well.
struct Trivial { int value; };
// A trivial destructor does not imply a trivial assignment operator.
struct Assigned { Assigned& operator=(const Assigned&) { return *this; } };
template void access(std::optional<Trivial>&);
template void access(std::optional<Assigned>&);
template void access(std::optional<int>&);
template void access(std::optional<std::string>&);
)cpp";
  if (Header == "variant" && Is({"_Storage", "_Get", "swap"}))
    return R"cpp(
#include <variant>
#include <string>
#include <tuple>
#include <vector>
template<class V, size_t... I> void inspect(V&& v, std::index_sequence<I...>) {
  ((void)std::get<I>(std::forward<V>(v)), ...);
  (void)std::visit([](auto&&){ return 1; },std::forward<V>(v));
  std::visit([](auto&&){},std::forward<V>(v));
}
template<class V> void access(V& v) {
  std::make_index_sequence<std::variant_size_v<V>> indices;
  inspect(v,indices); inspect(std::as_const(v),indices);
  inspect(std::move(v),indices); inspect(std::move(std::as_const(v)),indices);
  auto a = v; auto b = std::move(a); a = b; b = std::move(a); b.swap(v);
}
static void examples(std::variant<std::string,std::string,std::string,std::string>& a,
                     std::variant<int,int,int,int>& b,
                     std::variant<std::vector<int>,std::tuple<int>>& c,
                     std::variant<std::pair<int,int>,int>& d) {
  std::variant<int,std::string> mixed;
  access(a); access(b); access(mixed); c.swap(c); d.swap(d);
}
)cpp";
  return {};
}

// Destroy the scratch AST after extracting ranges. Never translate locations
// from a different header or from an unsaved version of the input.
static void instantiateExamples(ParsedAST &AST, const ParseInputs &Inputs,
                                StringRef Code, HeaderBindings &Out) {
  Out.Requirements.emplace();
  ParseInputs Context;
  Context.TFS = Inputs.TFS;
  Context.CompileCommand = Inputs.CompileCommand;
  IgnoreDiagnostics Diags;
  auto CI = buildCompilerInvocation(Context, Diags);
  if (!CI || CI->getFrontendOpts().Inputs.size() != 1)
    return;
  auto &Main = CI->getFrontendOpts().Inputs.front();
  Main = FrontendInputFile((AST.tuPath() + ".clangd-examples.cpp").str(),
                           Main.getKind());
  CI->getPreprocessorOpts().addRemappedFile(
      AST.tuPath().str(),
      llvm::MemoryBuffer::getMemBufferCopy(Inputs.Contents, AST.tuPath())
          .release());
  auto Buf = llvm::MemoryBuffer::getMemBufferCopy(Code, Main.getFile());
  auto Clang = prepareCompilerInstance(
      std::move(CI), nullptr, std::move(Buf),
      Context.TFS->view(Context.CompileCommand.Directory), Diags);
  SyntaxOnlyAction Action;
  if (!Clang || !Action.BeginSourceFile(*Clang, Main))
    return;
  llvm::scope_exit End([&] { Action.EndSourceFile(); });
  if (auto Err = Action.Execute()) {
    llvm::consumeError(std::move(Err));
    return;
  }
  auto &Ctx = Clang->getASTContext();
  auto &SM = Ctx.getSourceManager();
  auto &FM = SM.getFileManager();
  auto File = FM.getOptionalFileRef(AST.tuPath());
  if (!File)
    return;
  auto Here = [&](SourceLocation L) {
    return L.isFileID() && L.isValid() &&
           SM.getFileEntryRefForID(SM.getFileID(L)) == File;
  };
  auto FID = SM.translateFile(*File);
  if (FID.isInvalid() || SM.getBufferData(FID) != Inputs.Contents)
    return;
  auto Record = [&](SourceLocation L, const NamedDecl *D) {
    if (L.isInvalid())
      return;
    bool Model = SM.isWrittenInMainFile(L);
    if ((!Model && !Here(L)) || !D || !D->getIdentifier() || D->isImplicit() ||
        D->isInvalidDecl() ||
        !isa<FieldDecl, FunctionDecl, CXXRecordDecl, TypedefNameDecl>(D))
      return;
    // CRT headers can redeclare the selected C function. Follow Clang's
    // redeclaration chain just as for a direct call in the main AST.
    if (auto *F = dyn_cast<FunctionDecl>(D); F && F->isExternC() &&
        !F->getCanonicalDecl()->isImplicit() && !F->getDefinition() &&
        F->getCanonicalDecl()->getLocation().isValid())
      D = F->getCanonicalDecl();
    auto Dest = nameLocation(*D, SM);
    if (!Dest.isFileID() || !SM.isInSystemHeader(Dest) || Dest == L)
      return;
    clang::Token T;
    if (Lexer::getRawToken(L, T, SM, Ctx.getLangOpts()) ||
        Lexer::getSpelling(T, SM, Ctx.getLangOpts()) != D->getName())
      return;
    auto Target = makeLocation(Ctx, Dest, AST.tuPath());
    if (!Target)
      return;
    if (Model) {
      if (auto *M = dyn_cast<CXXMethodDecl>(D))
        (*Out.Requirements)[M->getNameAsString()].push_back(
            {{M->getNameAsString(), *Target, std::nullopt, getSymbolID(M)},
             M->getMinRequiredArguments(),
             M->getNumParams(),
             M->isConst()});
      return;
    }
    auto R = halfOpenToRange(SM, CharSourceRange::getCharRange(
                                     L, L.getLocWithOffset(T.getLength())));
    auto &Entry = Out.References[R.start];
    Entry.Spelling = R;
    if (!llvm::any_of(Entry.Targets, [&](const LocatedSymbol &S) {
          return S.PreferredDeclaration == *Target;
        }))
      Entry.Targets.push_back(
          {D->getNameAsString(), *Target, std::nullopt, getSymbolID(D)});
  };
  auto VisitType = [&](auto &&Self, TypeLoc L, auto &WalkExpr) -> void {
    for (; !L.isNull(); L = L.getNextTypeLoc()) {
      if (auto Alias = L.getAs<TypedefTypeLoc>())
        Record(Alias.getNameLoc(), Alias.getTypePtr()->getDecl());
      if (auto Tag = L.getAs<TagTypeLoc>())
        if (auto *R = dyn_cast<CXXRecordDecl>(Tag.getDecl()))
          if (auto *Def = R->getDefinition())
            Record(Tag.getNameLoc(), Def);
      if (auto DT = L.getAs<DecltypeTypeLoc>())
        WalkExpr(WalkExpr, DT.getUnderlyingExpr());
      if (auto T = L.getAs<TemplateSpecializationTypeLoc>())
        for (unsigned I = 0; I < T.getNumArgs(); ++I) {
          auto A = T.getArgLoc(I);
          if (A.getArgument().getKind() == TemplateArgument::Type)
            if (auto *Info = A.getTypeSourceInfo())
              Self(Self, Info->getTypeLoc(), WalkExpr);
        }
    }
  };
  llvm::SmallPtrSet<const Decl *, 32> Seen;
  auto Visit = [&](auto &&Self, const Stmt *S) -> void {
    if (!S)
      return;
    // The lambda's body still contains dependent expressions. Its concrete
    // call operators live on a local closure, outside the namespace walk.
    if (auto *L = dyn_cast<LambdaExpr>(S))
      if (auto *Op = L->getDependentCallOperator())
        for (auto *F : Op->specializations())
          if (!F->isInvalidDecl() && !F->isDependentContext() &&
              F->doesThisDeclarationHaveABody() && Seen.insert(F).second)
            Self(Self, F->getBody());
    if (auto *New = dyn_cast<CXXNewExpr>(S))
      if (auto *Info = New->getAllocatedTypeSourceInfo())
        VisitType(VisitType, Info->getTypeLoc(), Self);
    if (auto *Cast = dyn_cast<ExplicitCastExpr>(S))
      if (auto *Info = Cast->getTypeInfoAsWritten())
        VisitType(VisitType, Info->getTypeLoc(), Self);
    if (auto *DS = dyn_cast<DeclStmt>(S))
      for (auto *D : DS->decls())
        if (auto *Alias = dyn_cast<TypedefNameDecl>(D))
          if (auto *Info = Alias->getTypeSourceInfo())
            VisitType(VisitType, Info->getTypeLoc(), Self);
    if (auto *M = dyn_cast<MemberExpr>(S))
      Record(M->getMemberLoc(), M->getMemberDecl());
    if (auto *D = dyn_cast<DeclRefExpr>(S))
      Record(D->getLocation(), D->getDecl());
    for (auto *Child : S->children())
      Self(Self, Child);
  };
  auto Walk = [&](auto &&Self, const Decl *D) -> void {
    if (!D || !Seen.insert(D).second || D->isInvalidDecl())
      return;
    if (auto *FT = dyn_cast<FunctionTemplateDecl>(D)) {
      for (auto *F : FT->specializations())
        Self(Self, F);
    } else if (auto *CT = dyn_cast<ClassTemplateDecl>(D)) {
      for (auto *R : CT->specializations())
        Self(Self, R);
    } else if (auto *Friend = dyn_cast<FriendDecl>(D)) {
      Self(Self, Friend->getFriendDecl());
    } else if (auto *FD = dyn_cast<FunctionDecl>(D)) {
      if (FD->isDependentContext() ||
          (!Here(FD->getLocation()) &&
           !(SM.isWrittenInMainFile(FD->getLocation()) && FD->getIdentifier() &&
             FD->getName() == "requirements")))
        return;
      if (FD->doesThisDeclarationHaveABody())
        Visit(Visit, FD->getBody());
      if (auto *Ctor = dyn_cast<CXXConstructorDecl>(FD))
        for (auto *Init : Ctor->inits())
          Visit(Visit, Init->getInit());
      if (auto *DT = dyn_cast<DecltypeType>(FD->getReturnType().getTypePtr()))
        Visit(Visit, DT->getUnderlyingExpr());
      if (auto *Info = FD->getTypeSourceInfo())
        VisitType(VisitType, Info->getTypeLoc(), Visit);
      if (llvm::sys::path::filename(AST.tuPath()) == "eh.h")
        for (auto *P : FD->parameters())
          if (auto *Info = P->getTypeSourceInfo())
            VisitType(VisitType, Info->getTypeLoc(), Visit);
      if (auto *FPT = FD->getType()->getAs<FunctionProtoType>())
        Visit(Visit, FPT->getNoexceptExpr());
    } else if (isa<TranslationUnitDecl, NamespaceDecl, LinkageSpecDecl,
                   CXXRecordDecl, ExportDecl>(D)) {
      for (auto *Child : cast<DeclContext>(D)->decls())
        Self(Self, Child);
    }
  };
  Walk(Walk, Ctx.getTranslationUnitDecl());
}

static std::vector<LocatedSymbol> exampleTargets(ParsedAST &AST,
                                                 const ParseInputs &Inputs,
                                                 const SpelledWord &Word,
                                                 Position Pos) {
  if (!Word.SpelledToken || !Word.LikelyIdentifier ||
      !AST.getLangOpts().CPlusPlus20)
    return {};
  auto Header = llvm::sys::path::filename(AST.tuPath());
  auto Code = exampleSource(Header, Word.Text);
  if (Code.empty() || !systemHeader(AST))
    return {};
  auto &SM = AST.getSourceManager();
  unsigned Offset = SM.getFileOffset(Word.Location);
  auto Tree =
      SelectionTree::createRight(AST.getASTContext(), AST.getTokens(), Offset,
                                 Offset + Word.SpelledToken->length());
  auto *N = Tree.commonAncestor();
  bool Assertion =
      Header == "flat_set" && Word.Text == "end" &&
      isDiscardedArgument(Word, AST) &&
      Word.SpelledToken !=
          AST.getTokens().spelledTokens(SM.getMainFileID()).begin() &&
      Word.SpelledToken[-1].kind() == tok::period;
  bool ForwardType = N && N->ASTNode.get<TypeLoc>() &&
                     (Header == "eh.h" || Header == "__msvc_chrono.hpp" ||
                      (Header.equals_insensitive("ppltasks.h") &&
                       Word.Text == "_AsyncKind"));
  if (!ForwardType && !Assertion &&
      (!N || !(N->ASTNode.get<CXXDependentScopeMemberExpr>() ||
               (N->ASTNode.get<DependentScopeDeclRefExpr>() &&
                Header.equals_insensitive("safeint.h")) ||
               (N->ASTNode.get<UnresolvedMemberExpr>() &&
                (Header == "atomic" || Header == "xstring" ||
                 Header == "variant" || Header == "__msvc_string_view.hpp" ||
                 Word.Text == "insert" || Word.Text == "append" ||
                 Word.Text == "assign" || Word.Text == "reset")) ||
               N->ASTNode.get<UnresolvedLookupExpr>())))
    return {};
  // Do not let a particular allocator's instantiations decide ADL or
  // reduce vector<T>::swap to one specialization.
  if (Word.Text == "swap" && Header != "variant") {
    if (auto *L = N->ASTNode.get<UnresolvedLookupExpr>()) {
      if (L->requiresADL() || !L->getQualifier())
        return {};
    } else if (Header != "stacktrace" && !Header.equals_insensitive("ppltasks.h"))
      return {};
  }
  // Only a cast to a fixed duration determines the rep. The expression
  // abs(d.count()) on an arbitrary duration must keep the other overloads.
  if (Header == "chrono" && Word.Text == "abs") {
    auto *Call = N->Parent ? N->Parent->ASTNode.get<CallExpr>() : nullptr;
    auto *Count = Call && Call->getNumArgs() == 1
                      ? dyn_cast<CallExpr>(Call->getArg(0)->IgnoreParenImpCasts())
                      : nullptr;
    auto *Access = Count ? dyn_cast<CXXDependentScopeMemberExpr>(
                               Count->getCallee()->IgnoreParenImpCasts())
                         : nullptr;
    auto *Cast = Access && !Access->isImplicitAccess()
                     ? dyn_cast<CallExpr>(Access->getBase()->IgnoreParenImpCasts())
                     : nullptr;
    auto *Lookup = Cast ? dyn_cast<UnresolvedLookupExpr>(
                              Cast->getCallee()->IgnoreParenImpCasts())
                        : nullptr;
    if (!Lookup || Lookup->getNumTemplateArgs() == 0 ||
        Lookup->getTemplateArgs()[0].getArgument().isDependent())
      return {};
  }
  // Only the stream detection trait can borrow get() from requirements.
  // A pointer adapter must have a binding at the exact expression.
  bool StreamPointer = false;
  if (Header == "memory" && (Word.Text == "get" || Word.Text == "reset") &&
      !N->ASTNode.get<UnresolvedMemberExpr>()) {
    bool Adapter = false, ResetRequirement = false;
    for (auto *P = N; P; P = P->Parent) {
      if (auto *Part = P->ASTNode.get<ClassTemplatePartialSpecializationDecl>())
        StreamPointer |= Word.Text == "get" && Part->isInStdNamespace() &&
                         Part->getIdentifier() &&
                         Part->getName() == "_Can_stream_unique_ptr";
      if (auto *R = P->ASTNode.get<CXXRecordDecl>())
        Adapter |= R->isInStdNamespace() && R->getIdentifier() &&
                   (R->getName() == "inout_ptr_t" ||
                    (R->getName() == "out_ptr_t" && Word.Text == "reset"));
      if (auto *C = P->ASTNode.get<ConceptDecl>())
        ResetRequirement |= Word.Text == "reset" && C->isInStdNamespace() &&
                            C->getName() == "_Resettable_pointer";
    }
    auto *Call = N->Parent ? N->Parent->ASTNode.get<CallExpr>() : nullptr;
    if (!StreamPointer && !ResetRequirement &&
        !(Adapter && Call && (Word.Text == "get" || Call->getNumArgs())))
      return {};
  }
  if (Header == "atomic" && Word.Text != "fetch_add" &&
      Word.Text != "fetch_sub") {
    // Only probe dependent accesses through the storage pointer. A
    // particular example must not narrow an arbitrary atomic<T>.load().
    auto *M = N->ASTNode.get<CXXDependentScopeMemberExpr>();
    if (!M || M->isImplicitAccess() || !M->isArrow())
      return {};
  }
  if (!AST.SDKBindings)
    AST.SDKBindings = std::make_unique<HeaderBindings>();
  auto &Cache = *AST.SDKBindings;
  if (!Cache.Requirements)
    instantiateExamples(AST, Inputs, Code, Cache);
  auto Matches = Cache.lookup(Pos);
  // A generic reverse iterator has no concrete iterator type here. The
  // pointer and vector hidden friends exist only for checked iterators.
  // Keep the current bindings and isolate the extra instantiations from
  // both the live preprocessor and the project's index. An explicit user
  // setting must always win over this SDK default.
  if (Header == "xutility" && Word.Text == "_Verify_range" && N &&
      N->ASTNode.get<UnresolvedLookupExpr>()) {
    auto &PP = AST.getPreprocessor();
    auto *MI = PP.getMacroInfo(PP.getIdentifierInfo("_ITERATOR_DEBUG_LEVEL"));
    if (MI && MI->getNumTokens() == 1 &&
        llvm::sys::path::filename(SM.getFilename(MI->getDefinitionLoc()))
            .equals_insensitive("yvals.h") &&
        PP.getSpelling(MI->tokens().front()) == "0") {
      if (!Cache.Alternate) {
        Cache.Alternate = std::make_unique<HeaderBindings>();
        instantiateExamples(AST, Inputs, R"cpp(
#ifndef _ITERATOR_DEBUG_LEVEL
#define _ITERATOR_DEBUG_LEVEL 1
#endif
#include <vector>
#include <iterator>
static void checked(std::vector<int>& v, int* first, int* last) {
  std::_Adl_verify_range(v.rbegin(), v.rend());
  std::_Adl_verify_range(std::reverse_iterator(last), std::reverse_iterator(first));
}
)cpp",
                            *Cache.Alternate);
      }
      for (const auto &S : Cache.Alternate->lookup(Pos))
        if (!llvm::any_of(Matches, [&](const LocatedSymbol &Other) {
              return S.PreferredDeclaration == Other.PreferredDeclaration;
            }))
          Matches.push_back(S);
    }
  }
  // A requires-expression can be satisfied without materializing its
  // substituted body. Report concrete models separately from exact uses.
  if (Matches.empty()) {
    auto *M = N ? N->ASTNode.get<CXXDependentScopeMemberExpr>() : nullptr;
    auto *Call = N && N->Parent ? N->Parent->ASTNode.get<CallExpr>() : nullptr;
    bool Requirement = false;
    for (auto *P = N; P; P = P->Parent)
      Requirement |= P->ASTNode.get<RequiresExpr>() != nullptr;
    Requirement |= StreamPointer;
    if (Assertion || (M && !M->isImplicitAccess() && Call &&
                      (Requirement || Header == "__msvc_ranges_to.hpp" ||
                       Header == "__msvc_ranges_tuple_formatter.hpp" ||
                       (Header == "xmemory" && Word.Text == "max_size")))) {
      auto Found = Cache.Requirements->find(Word.Text.str());
      if (Found == Cache.Requirements->end())
        return {};
      unsigned Args = Call ? Call->getNumArgs() : 0;
      bool Variadic = Args && isa<PackExpansionExpr>(Call->getArg(Args - 1));
      for (const auto &Method : Found->second) {
        if (Args >= Method.MinArgs &&
            (Args <= Method.MaxArgs ||
             (Variadic && Args - 1 <= Method.MaxArgs)) &&
            (Method.Const || !M || !M->getBase()->getType().isConstQualified()))
          Matches.push_back(Method.Symbol);
      }
    }
  }
  // A shared parallel entry point can have one valid target per algorithm.
  // The bound on speculative requirements need not limit exact bindings.
  if ((Matches.size() > 12 && Header != "execution") ||
      !llvm::all_of(Matches, [&](auto &S) { return S.Name == Word.Text; }))
    return {};
  return Matches;
}

// Some language builtins have no C/C++ declaration at all. Their source
// is the compiler's TableGen record. Use the matching resource directory,
// and only a unique spelling that the active Clang recognizes by ID.
static std::optional<LocatedSymbol> builtinRecord(ParsedAST &AST, unsigned ID) {
  const auto &BI = AST.getASTContext().BuiltinInfo;
  if (!ID || BI.isTSBuiltin(ID) || !systemHeader(AST))
    return std::nullopt;
  const std::string Name = BI.getName(ID);
  if (!StringRef(Name).starts_with("__builtin_"))
    return std::nullopt;
  const auto &HS = AST.getPreprocessor().getHeaderSearchInfo();
  llvm::SmallString<256> Path(HS.getHeaderSearchOpts().ResourceDir);
  if (!llvm::sys::path::is_absolute(Path))
    return std::nullopt;
  llvm::sys::path::append(Path, "share", "clang", "Basic", "Builtins.td");
  auto &FM = AST.getSourceManager().getFileManager();
  auto Buf = FM.getVirtualFileSystem().getBufferForFile(Path);
  if (!Buf)
    return std::nullopt;
  StringRef Code = (*Buf)->getBuffer();
  std::string Quoted = "\"" + Name + "\"";
  auto At = Code.find(Quoted);
  if (At == StringRef::npos || Code.find(Quoted, At + 1) != StringRef::npos)
    return std::nullopt;
  auto Prefix = Code.take_front(At).rsplit('\n').second.trim();
  if (!Prefix.consume_front("let Spellings") ||
      !Prefix.ltrim().starts_with("= ["))
    return std::nullopt;
  Location L{URIForFile::canonicalize(Path, AST.tuPath()),
             {offsetToPosition(Code, At + 1),
              offsetToPosition(Code, At + 1 + Name.size())}};
  return LocatedSymbol{Name, L, L, {}};
}

// When static analysis is off, SAL's annotation macros consume their
// parameter list. Only expose actual macro expansions observed in the
// analysis configuration, never declarations created by token pasting.
static std::vector<LocatedSymbol> annotationTargets(ParsedAST &AST,
                                                    const ParseInputs &Inputs,
                                                    const SpelledWord &Word,
                                                    Position Pos) {
  auto &PP = AST.getPreprocessor();
  if (PP.isMacroDefined("_PREFAST_") || !systemHeader(AST) ||
      !isDiscardedArgument(Word, AST))
    return {};
  for (auto E : AST.getTokens().expansionsOverlapping({Word.SpelledToken, 1})) {
    if (E.Spelled.empty() || !E.Expanded.empty())
      continue;
    auto Name = E.Spelled.front().text(AST.getSourceManager());
    if (Name != "__ANNOTATION" && Name != "__PRIMOP" && Name != "__QUALIFIER")
      continue;
    if (!AST.SDKBindings)
      AST.SDKBindings = std::make_unique<HeaderBindings>();
    auto &Alternate = AST.SDKBindings->Alternate;
    if (!Alternate) {
      ParseInputs Context;
      Context.TFS = Inputs.TFS;
      Context.CompileCommand = Inputs.CompileCommand;
      Context.Contents = Inputs.Contents;
      auto &Args = Context.CompileCommand.CommandLine;
      Args.insert(llvm::find(Args, "--"), "-D_PREFAST_=1");
      Alternate = std::make_unique<HeaderBindings>(
          collectHeaderBindings(AST.tuPath(), Context, true));
    }
    auto Results = Alternate->lookup(Pos);
    auto &FM = AST.getSourceManager().getFileManager();
    auto Entry = FM.getOptionalFileRef(AST.tuPath());
    llvm::erase_if(Results, [&](const LocatedSymbol &S) {
      return !Entry || S.Name != Word.Text || !S.Definition ||
             S.PreferredDeclaration != *S.Definition ||
             FM.getOptionalFileRef(S.Definition->uri.file()) != Entry ||
             S.Definition->range.contains(Pos);
    });
    return Results;
  }
  return {};
}

static std::vector<LocatedSymbol>
libraryRequirement(ParsedAST &AST, const SpelledWord &W);

// Even when a CRT wrapper is disabled, its secure API parameter names the
// size-taking function, not the array-reference overload generated by another
// macro. Require a single identifier at that parameter in the active macro.
static bool secureAPIArgument(ParsedAST &AST, const SpelledWord &W) {
  if (!W.SpelledToken || W.ExpandedToken)
    return false;
  auto &PP = AST.getPreprocessor();
  for (auto E : AST.getTokens().expansionsOverlapping({W.SpelledToken, 1})) {
    auto Tokens = E.Spelled;
    if (Tokens.size() < 4 || Tokens[1].kind() != tok::l_paren)
      continue;
    auto M = locateMacroAt(Tokens.front(), PP);
    if (!M || !M->Info->isFunctionLike())
      continue;
    int Param = M->Info->getParameterNum(PP.getIdentifierInfo("_SecureFuncName"));
    if (Param < 0)
      continue;
    unsigned Depth = 0;
    for (size_t I = 2; I + 1 < Tokens.size(); ++I) {
      if (Tokens[I].location() == W.Location)
        return !Depth && !Param &&
               (I == 2 || Tokens[I - 1].kind() == tok::comma) &&
               (Tokens[I + 1].kind() == tok::comma ||
                Tokens[I + 1].kind() == tok::r_paren);
      if (Tokens[I].kind() == tok::l_paren)
        ++Depth;
      else if (Tokens[I].kind() == tok::r_paren && Depth)
        --Depth;
      else if (!Depth && Tokens[I].kind() == tok::comma)
        --Param;
    }
  }
  return false;
}

static std::optional<LocatedSymbol> localCRTFunction(ParsedAST &AST,
                                                     StringRef Name) {
  auto &Ctx = AST.getASTContext();
  auto &SM = Ctx.getSourceManager();
  auto *ID = AST.getPreprocessor().getIdentifierInfo(Name);
  const FunctionDecl *API = nullptr;
  for (auto *D : Ctx.getTranslationUnitDecl()->lookup(ID)) {
    auto *F = dyn_cast<FunctionDecl>(D);
    if (!F || F->isImplicit() || F->isInvalidDecl() ||
        F->getDescribedFunctionTemplate() || !F->getLocation().isFileID() ||
        !SM.isWrittenInMainFile(F->getLocation()))
      continue;
    if (API && F->getCanonicalDecl() != API->getCanonicalDecl())
      return std::nullopt;
    API = F;
  }
  if (API)
    if (auto L = makeLocation(Ctx, API->getLocation(), AST.tuPath()))
      return LocatedSymbol{Name.str(), *L, std::nullopt, getSymbolID(API)};
  return std::nullopt;
}

std::vector<LocatedSymbol>
locateSDKReferent(ParsedAST &AST, const ParseInputs &Inputs, Position Pos) {
  if (!AST.getLangOpts().MSVCCompat || Inputs.CompileCommand.Heuristic.empty())
    return {};
  auto Name = llvm::sys::path::filename(AST.tuPath());
  bool Intrinsics = Name.ends_with_insensitive("intrin.h") &&
                    !Name.equals_insensitive("intrin.h");
  bool Cancellation = Name.equals_insensitive("pplcancellation_token.h");
  bool Fragment = Intrinsics || Name.ends_with_insensitive("_internal.h") ||
                  Name.equals_insensitive("xkeycheck.h") || Cancellation;
  unsigned Builtin = 0;
  std::string Intrinsic;
  if (!Fragment || Cancellation) {
    auto CurLoc = sourceLocationInMainFile(AST.getSourceManager(), Pos);
    if (!CurLoc) {
      llvm::consumeError(CurLoc.takeError());
      return {};
    }
    auto Word =
        SpelledWord::touching(*CurLoc, AST.getTokens(), AST.getLangOpts());
    if (Word && !Word->ExpandedToken && Word->LikelyIdentifier &&
        Name.equals_insensitive("sal.h"))
      if (auto Found = annotationTargets(AST, Inputs, *Word, Pos);
          !Found.empty())
        return Found;
    // Macro history and even spelled tokens can be absent in a preamble.
    // Replay directives once, including continued replacement lists.
    auto &SM = AST.getSourceManager();
    auto Prefix = sourcePrefix(*CurLoc, SM).rsplit('\n').second.ltrim();
    bool Directive = Prefix.consume_front("#");
    Prefix = Prefix.ltrim();
    bool Conditional = Directive && (Prefix.starts_with("elif") ||
                                     Prefix.starts_with("if") ||
                                     Prefix.starts_with("pragma"));
    bool Replacement =
        (Directive && Prefix.consume_front("define") && !Prefix.trim().empty()) ||
        (!Directive && sourcePrefix(*CurLoc, SM).rsplit('\n').first.rtrim().ends_with("\\"));
    if (!Fragment && (Conditional || Replacement) && Word && !Word->ExpandedToken &&
        Word->LikelyIdentifier && systemHeader(AST) &&
        (!Word->SpelledToken ||
         !locateMacroAt(*Word->SpelledToken, AST.getPreprocessor()))) {
      if (!AST.SDKBindings)
        AST.SDKBindings = Name.equals_insensitive("tchar.h")
                              ? std::make_unique<HeaderBindings>(
                                    crtMacroAliases(AST, Inputs))
                              : std::make_unique<HeaderBindings>();
      if (!AST.SDKBindings->Directives)
        AST.SDKBindings->Directives = std::make_unique<HeaderBindings>(
            collectHeaderBindings(AST.tuPath(), Inputs, true));
      auto Result = AST.SDKBindings->Directives->lookup(Pos);
      if (!Result.empty() && llvm::all_of(Result, [&](auto &S) {
            return Word->Text == S.Name;
          }))
        return Result;
    }
    if (Word && !Word->ExpandedToken && Word->LikelyIdentifier &&
        Name.equals_insensitive("tchar.h") && Word->SpelledToken) {
      if (systemHeader(AST) && secureAPIArgument(AST, *Word))
        if (auto API = localCRTFunction(AST, Word->Text))
          return {std::move(*API)};
      if (!AST.SDKBindings)
        AST.SDKBindings =
            std::make_unique<HeaderBindings>(crtMacroAliases(AST, Inputs));
      return AST.SDKBindings->lookup(Pos);
    }
    if (Word && Word->ExpandedToken && Word->LikelyIdentifier &&
        Word->Text.starts_with("_"))
      Builtin =
          AST.getPreprocessor().getIdentifierInfo(Word->Text)->getBuiltinID();
    // Prefer the actual C runtime declaration in this translation unit
    // to a machine intrinsic from an auxiliary compilation.
    if (Builtin && Word && !Word->Text.starts_with("__") && systemHeader(AST)) {
      auto *ID = AST.getPreprocessor().getIdentifierInfo(Word->Text);
      for (auto *D : AST.getASTContext().getTranslationUnitDecl()->lookup(ID))
        if (auto *FD = dyn_cast<FunctionDecl>(D))
          for (auto *F : FD->redecls()) {
            auto Loc = F->getLocation();
            if (F->isImplicit() || F->isInvalidDecl() || Loc.isInvalid() ||
                !Loc.isFileID() || !SM.isInSystemHeader(Loc) ||
                F->getBuiltinID() != Builtin)
              continue;
            if (auto L = makeLocation(AST.getASTContext(), Loc, AST.tuPath()))
              return {{F->getNameAsString(), *L, std::nullopt, getSymbolID(F)}};
          }
    }
    if (Word && Word->Text.starts_with("__") &&
        isDiscardedArgument(*Word, AST) && Name.equals_insensitive("cmath"))
      Intrinsic = Word->Text.str();
    if (!Builtin && !Fragment && Intrinsic.empty() && Word) {
      // Comparison friends access the underlying sequence through the
      // derived object. Prefer actual instantiations to arbitrary ranges
      // that merely expose begin/end or an unrelated count insertion.
      if (Name == "filesystem" && Word->Text == "_Unwrapped")
        if (auto Bound = exampleTargets(AST, Inputs, *Word, Pos); !Bound.empty())
          return Bound;
      if (Name == "flat_set" && (Word->Text == "begin" ||
                                 Word->Text == "end" || Word->Text == "size" ||
                                 Word->Text == "erase" || Word->Text == "clear" ||
                                 Word->Text == "insert") &&
          Word->ExpandedToken)
        if (auto Bound = exampleTargets(AST, Inputs, *Word, Pos);
            !Bound.empty())
          return Bound;
      if (auto Models = libraryRequirement(AST, *Word); !Models.empty()) {
        // Allocator requirements also have private implementations in the
        // standard library. Keep the public models and the concrete bindings.
        if (Word->Text == "deallocate")
          for (auto &S : exampleTargets(AST, Inputs, *Word, Pos))
            if (llvm::none_of(Models, [&](const LocatedSymbol &Other) {
                  return S.PreferredDeclaration == Other.PreferredDeclaration;
                }))
              Models.push_back(std::move(S));
        return Models;
      }
      // Prefer a provider identified by the receiver type over methods
      // from unrelated sample instantiations with the same name.
      if (auto Direct = forwardDeclaredMember(AST, Inputs, *Word);
          !Direct.empty())
        return Direct;
      if (auto Examples = exampleTargets(AST, Inputs, *Word, Pos);
          !Examples.empty())
        return Examples;
    }
    if (!Builtin && !Fragment && Intrinsic.empty())
      return {};
  }
  if (!AST.SDKBindings)
    AST.SDKBindings = Fragment ? std::make_unique<HeaderBindings>(sdkBindings(
                                     AST, Inputs, Intrinsics, false))
                               : std::make_unique<HeaderBindings>();
  if (Builtin || !Intrinsic.empty()) {
    if (!AST.SDKBindings->SearchedBuiltins) {
      auto Source = sdkBindings(AST, Inputs, false, true);
      AST.SDKBindings->Builtins = std::move(Source.Builtins);
      AST.SDKBindings->IntrinsicDeclarations =
          std::move(Source.IntrinsicDeclarations);
      AST.SDKBindings->SearchedBuiltins = true;
    }
    if (!Intrinsic.empty()) {
      auto &Decls = AST.SDKBindings->IntrinsicDeclarations;
      auto D = Decls.find(Intrinsic);
      if (D != Decls.end())
        return {D->second};
    }
    auto It = AST.SDKBindings->Builtins.find(Builtin);
    if (It != AST.SDKBindings->Builtins.end())
      return {It->second};
    if (Builtin)
      if (auto Record = builtinRecord(AST, Builtin)) {
        AST.SDKBindings->Builtins.emplace(Builtin, *Record);
        return {*Record};
      }
    return {};
  }
  // Keep actual instantiations separate from the indexer's broader lookup.
  // A template parameter slot alone cannot distinguish the specializations
  // selected by the two directions of a non-commutative operation.
  if (Fragment && Name.equals_insensitive("safeint_internal.h") &&
      AST.getLangOpts().CPlusPlus17 && systemHeader(AST)) {
    auto Loc = sourceLocationInMainFile(AST.getSourceManager(), Pos);
    if (!Loc)
      llvm::consumeError(Loc.takeError());
    else if (auto *Tok = syntax::spelledIdentifierTouching(*Loc, AST.getTokens())) {
      auto Code = exampleSource(Name, Tok->text(AST.getSourceManager()));
      if (!Code.empty()) {
        auto &Examples = AST.SDKBindings->Alternate;
        if (!Examples) {
          Examples = std::make_unique<HeaderBindings>();
          instantiateExamples(AST, Inputs, Code, *Examples);
        }
        if (auto Found = Examples->lookup(Pos); !Found.empty())
          return Found;
      }
    }
  }
  return AST.SDKBindings->lookup(Pos);
}

// A disabled function-like macro can consume its entire argument list. It
// leaves no DeclRefExpr, so a nearby occurrence in a different template is
// not evidence. Restrict parameter recovery to lexical enclosing declarations.
static bool isDiscardedArgument(const SpelledWord &W, const ParsedAST &AST) {
  if (W.ExpandedToken || !W.SpelledToken || !W.LikelyIdentifier)
    return false;
  for (auto E : AST.getTokens().expansionsOverlapping({W.SpelledToken, 1}))
    if (E.Spelled.size() > 2 && E.Spelled.front().kind() == tok::identifier &&
        E.Spelled[1].kind() == tok::l_paren &&
        E.Spelled.front().location() != W.Location)
      return true;
  return false;
}

// Record candidates only from declarations Clang has made visible for this
// SDK header. The normal project index intentionally drops reserved members.
// This table lives with the AST; no declarations escape across file versions.
static bool systemHeader(ParsedAST &AST) {
  if (!AST.getLangOpts().MSVCCompat)
    return false;
  auto &FM = AST.getSourceManager().getFileManager();
  auto Dir =
      FM.getOptionalDirectoryRef(llvm::sys::path::parent_path(AST.tuPath()));
  if (!Dir)
    return false;
  auto &HS = AST.getPreprocessor().getHeaderSearchInfo();
  return std::any_of(
      HS.system_dir_begin(), HS.system_dir_end(),
      [&](const DirectoryLookup &D) { return D.getDirRef() == Dir; });
}

static void collectVisibleMembers(ParsedAST &AST) {
  AST.VisibleMembers = std::make_unique<ParsedAST::MemberMap>();
  auto Visit = [&](auto &&Self, const Decl *D) -> void {
    if (!D || D->isImplicit() || D->isInvalidDecl())
      return;
    // A ConceptDecl is itself the target. Unlike a class or function
    // template it has no underlying templated declaration.
    if (const auto *TD = dyn_cast<TemplateDecl>(D); TD && !isa<ConceptDecl>(D))
      D = TD->getTemplatedDecl();
    if (!D || D->isImplicit() || D->isInvalidDecl())
      return;
    if (const auto *ND = dyn_cast<NamedDecl>(D)) {
      if (const auto *ID = ND->getIdentifier()) {
        auto *Scope = ND->getDeclContext()->getRedeclContext();
        if (isa<EnumConstantDecl>(ND) ||
            (Scope->isRecord() &&
             isa<FieldDecl, CXXMethodDecl, VarDecl, TypedefNameDecl, TagDecl>(
                 ND)))
          (*AST.VisibleMembers)[ID].push_back(ND);
        else if (Scope->isFileContext() &&
                 isa<VarDecl, FunctionDecl, TypedefNameDecl, TagDecl,
                     ConceptDecl>(ND))
          (*AST.VisibleMembers)[ID].push_back(ND);
      }
    }
    if (isa<NamespaceDecl, LinkageSpecDecl, CXXRecordDecl, EnumDecl,
            ExportDecl>(D))
      for (auto *Child : cast<DeclContext>(D)->decls())
        Self(Self, Child);
  };
  for (const auto *D : AST.getASTContext().getTranslationUnitDecl()->decls())
    Visit(Visit, D);
}

static std::vector<LocatedSymbol>
navigationCandidates(ParsedAST &AST, ArrayRef<const NamedDecl *> Found,
                     unsigned Limit = 5) {
  auto &Ctx = AST.getASTContext();
  auto &SM = AST.getSourceManager();
  std::vector<LocatedSymbol> Results;
  for (auto *D : Found) {
    auto *Preferred = getPreferredDecl(D);
    if (isa<CXXRecordDecl, TypedefNameDecl>(D) && !D->isImplicit() &&
        D->getLocation().isFileID())
      Preferred = D;
    auto Loc = makeLocation(Ctx, nameLocation(*Preferred, SM), AST.tuPath());
    if (!Loc || llvm::any_of(Results, [&](const LocatedSymbol &S) {
          return S.PreferredDeclaration == *Loc;
        }))
      continue;
    LocatedSymbol S{D->getNameAsString(), *Loc, std::nullopt, getSymbolID(D)};
    if (auto *Def = getDefinition(Preferred))
      S.Definition = makeLocation(Ctx, nameLocation(*Def, SM), AST.tuPath());
    Results.push_back(std::move(S));
    if (Results.size() > Limit)
      return {};
  }
  return Results;
}

static const NamedDecl *enclosingParameter(ParsedAST &AST,
                                           const SpelledWord &W) {
  auto &SM = AST.getSourceManager();
  auto Tokens = AST.getTokens().spelledTokens(SM.getMainFileID());
  if (!W.SpelledToken || W.SpelledToken == Tokens.begin())
    return nullptr;
  auto Prev = W.SpelledToken[-1].kind();
  bool Qualifier = W.SpelledToken + 1 != Tokens.end() &&
                   W.SpelledToken[1].kind() == tok::coloncolon;
  if (((Prev == tok::period || Prev == tok::arrow) && !Qualifier) ||
      Prev == tok::coloncolon)
    return nullptr;
  auto *ID = AST.getPreprocessor().getIdentifierInfo(W.Text);
  const NamedDecl *Found = nullptr;
  auto Consider = [&](const NamedDecl *P) {
    if (P->getIdentifier() == ID &&
        (!Qualifier || isa<TemplateTypeParmDecl>(P)) &&
        SM.isBeforeInTranslationUnit(P->getLocation(), W.Location))
      Found = P;
  };
  auto Visit = [&](auto &&Self, const Decl *D) -> void {
    if (!D || D->isImplicit() || D->isInvalidDecl() ||
        !SM.isPointWithin(W.Location, SM.getExpansionLoc(D->getBeginLoc()),
                          SM.getExpansionLoc(D->getEndLoc())))
      return;
    if (const auto *TD = dyn_cast<TemplateDecl>(D)) {
      for (auto *P : *TD->getTemplateParameters())
        Consider(P);
      D = TD->getTemplatedDecl();
      if (!D)
        return;
    }
    if (auto *Partial = dyn_cast<ClassTemplatePartialSpecializationDecl>(D))
      for (auto *P : *Partial->getTemplateParameters())
        Consider(P);
    if (const auto *FD = dyn_cast<FunctionDecl>(D)) {
      for (auto *P : FD->parameters())
        Consider(P);
      // Out-of-line definitions have their own enclosing template lists.
      for (auto *List : FD->getTemplateParameterLists())
        for (auto *P : *List)
          Consider(P);
      if (!Found && !Qualifier && !W.ExpandedToken)
        if (auto *MD = dyn_cast<CXXMethodDecl>(FD)) {
          auto Members = MD->getParent()->lookup(ID);
          if (Members.isSingleResult()) {
            auto *M = *Members.begin();
            if (auto *Anonymous = dyn_cast<IndirectFieldDecl>(M))
              Found = Anonymous->getAnonField();
            else if (isa<VarDecl, EnumConstantDecl, CXXMethodDecl, FieldDecl,
                    TypedefNameDecl, TagDecl, UnresolvedUsingTypenameDecl>(M))
              Found = M;
          } else if (!Members.empty()) {
            auto *Tok = W.SpelledToken;
            if (Tok + 2 < Tokens.end() && Tok[1].kind() == tok::l_paren &&
                Tok[2].kind() == tok::r_paren)
              for (auto *M : Members)
                if (auto *Method = dyn_cast<CXXMethodDecl>(M))
                  if (Method->getMinRequiredArguments() == 0 &&
                      (!MD->isConst() || Method->isConst()) &&
                      (!Found || Method->isConst() == MD->isConst()))
                    Found = M;
          } else if (Members.empty() && MD->getParent()->hasDefinition()) {
            HeuristicResolver Resolver(AST.getASTContext());
            auto Inherited = Resolver.lookupDependentName(
                MD->getParent()->getDefinition(), ID,
                [](const NamedDecl *) { return true; });
            if (Inherited.size() == 1)
              Found = Inherited.front();
          }
        }
      if (!W.ExpandedToken && !Found && !Qualifier)
        for (auto *DC = FD->getDeclContext(); DC; DC = DC->getParent()) {
          if (!DC->isNamespace())
            continue;
          auto Visible = DC->lookup(ID);
          if (Visible.empty())
            continue;
          if (Visible.isSingleResult()) {
            auto *Target = *Visible.begin();
            if (auto *Template = dyn_cast<TemplateDecl>(Target);
                Template && Template->getTemplatedDecl())
              Target = Template->getTemplatedDecl();
            if (isa<ConceptDecl, TagDecl, TypedefNameDecl, VarDecl>(Target))
              Consider(Target);
          }
          break;
        }
      // An erased assertion has no DeclRefExpr. Follow only the chain of
      // enclosing blocks, so earlier siblings cannot leak their locals.
      if (!W.ExpandedToken && FD->doesThisDeclarationHaveABody()) {
        auto Block = [&](auto &&Walk, const Stmt *S) -> void {
          if (!S || !SM.isPointWithin(W.Location,
                                     SM.getExpansionLoc(S->getBeginLoc()),
                                     SM.getExpansionLoc(S->getEndLoc())))
            return;
          if (auto *L = dyn_cast<LambdaExpr>(S))
            for (auto *P : L->getCallOperator()->parameters())
              Consider(P);
          for (const Stmt *Child : S->children()) {
            if (!Child)
              continue;
            if (isa<CompoundStmt, ForStmt, CXXForRangeStmt, IfStmt,
                    SwitchStmt, WhileStmt>(S))
              if (auto *Decls = dyn_cast<DeclStmt>(Child))
                for (auto *Local : Decls->decls()) {
                  if (auto *Bindings = dyn_cast<DecompositionDecl>(Local))
                    for (auto *B : Bindings->bindings())
                      Consider(B);
                  if (auto *ND = dyn_cast<NamedDecl>(Local))
                    Consider(ND);
                }
            Walk(Walk, Child);
          }
        };
        Block(Block, FD->getBody());
      }
    }
    if (isa<NamespaceDecl, LinkageSpecDecl, CXXRecordDecl, ExportDecl>(D))
      for (auto *Child : cast<DeclContext>(D)->noload_decls())
        Self(Self, Child);
  };
  for (auto *D : AST.getLocalTopLevelDecls())
    Visit(Visit, D);
  return Found;
}

// An if constexpr check can narrow the receiver even when the function has
// no instantiations. Use only the positive arm and only traits applied to
// that receiver's template parameter. Do not guess from sibling branches.
static void
rememberConditionTypes(const SelectionTree::Node *Node, QualType Receiver,
                       ASTContext &Ctx,
                       llvm::function_ref<void(QualType)> Remember) {
  if (Receiver.isNull())
    return;
  Receiver = Receiver.getNonReferenceType().getUnqualifiedType();
  if (!Receiver->isTemplateTypeParmType())
    return;
  for (auto *P = Node; P && P->Parent; P = P->Parent) {
    auto *If = P->Parent->ASTNode.get<IfStmt>();
    if (!If || !If->isConstexpr() || If->getThen() != P->ASTNode.get<Stmt>())
      continue;
    auto *Cond = If->getCond()->IgnoreParenImpCasts();
    if (auto *Ref = dyn_cast<DeclRefExpr>(Cond))
      if (auto *Var = dyn_cast<VarDecl>(Ref->getDecl()))
        if (Var->isConstexpr() && Var->getInit())
          Cond = Var->getInit()->IgnoreParenImpCasts();
    auto *Compare = dyn_cast<BinaryOperator>(Cond);
    if (Compare && Compare->getOpcode() == BO_EQ)
      Cond = Compare->getLHS()->IgnoreParenImpCasts();
    auto *Test = dyn_cast<UnresolvedLookupExpr>(Cond);
    if (!Test || !Test->getName().isIdentifier() ||
        Test->decls_begin() == Test->decls_end())
      continue;
    auto *Trait = dyn_cast<VarTemplateDecl>(*Test->decls_begin());
    if (!Trait)
      continue;
    auto Args = Test->template_arguments();
    // A trait with one partial specialization can only yield a value
    // different from the primary's constant for that specialization.
    if (Compare && Compare->getOpcode() == BO_EQ && Args.size() == 1 &&
        Args.front().getArgument().getKind() == TemplateArgument::Type) {
      auto T = Args.front().getArgument().getAsType();
      if (auto *TD = dyn_cast<TypedefType>(T.getTypePtr()))
        T = TD->getDecl()->getUnderlyingType();
      if (auto *Alias = T->getAs<TemplateSpecializationType>())
        if (auto *TD = Alias->getTemplateName().getAsTemplateDecl();
            TD && TD->isInStdNamespace() && TD->getIdentifier() &&
            TD->getName() == "remove_cvref_t" &&
            Alias->template_arguments().size() == 1 &&
            Alias->template_arguments()[0].getKind() == TemplateArgument::Type)
          T = Alias->template_arguments()[0].getAsType();
      auto *Init = Trait->getTemplatedDecl()->getInit();
      auto *RHS = Compare->getRHS();
      Expr::EvalResult A, B;
      if (Init && !Init->isValueDependent() && !RHS->isValueDependent() &&
          Ctx.hasSameUnqualifiedType(Receiver, T) &&
          Init->EvaluateAsInt(A, Ctx) && RHS->EvaluateAsInt(B, Ctx) &&
          !llvm::APSInt::isSameValue(A.Val.getInt(), B.Val.getInt())) {
        SmallVector<VarTemplatePartialSpecializationDecl *> Parts;
        Trait->getPartialSpecializations(Parts);
        if (Parts.size() == 1 && Parts[0]->getTemplateArgs().size() == 1) {
          auto &Pattern = Parts[0]->getTemplateArgs()[0];
          if (Pattern.getKind() == TemplateArgument::Type)
            Remember(Pattern.getAsType());
        }
      }
      continue;
    }
    if (!Trait->isInStdNamespace())
      continue;
    if (Args.size() < 2 ||
        Args.front().getArgument().getKind() != TemplateArgument::Type ||
        !Ctx.hasSameUnqualifiedType(Receiver,
                                    Args.front().getArgument().getAsType()))
      continue;
    if (Trait->getName() != "is_same_v" && Trait->getName() != "_Is_any_of_v")
      continue;
    for (auto &Arg : Args.drop_front())
      if (Arg.getArgument().getKind() == TemplateArgument::Type)
        Remember(Arg.getArgument().getAsType());
    return;
  }
}

// A base class may implement a public template using a forwarded container
// type. Follow the derived class's base specifier back to the corresponding
// default argument, rather than picking an unrelated same-named member.
static void rememberDefaultTypes(const SelectionTree::Node *Node,
                                 QualType Receiver,
                                 llvm::function_ref<void(QualType)> Remember,
                                 const DeclContext *Owner = nullptr) {
  if (Receiver.isNull())
    return;
  if (auto *Spec = Receiver->getAs<TemplateSpecializationType>())
    if (auto *Alias = Spec->getTemplateName().getAsTemplateDecl();
        Alias && Alias->isInStdNamespace() && Alias->getIdentifier() &&
        Alias->getName() == "type_identity_t" &&
        Spec->template_arguments().size() == 1 &&
        Spec->template_arguments()[0].getKind() == TemplateArgument::Type)
      Receiver = Spec->template_arguments()[0].getAsType();
  auto *Param = Receiver.getNonReferenceType()->getAs<TemplateTypeParmType>();
  if (!Param)
    return;
  if (auto *D = Param->getDecl(); D && D->hasDefaultArgument())
    Remember(D->getDefaultArgument().getArgument().getAsType());
  // Out-of-line definitions have their own parameters. The default may
  // only be present on the original declaration of the function template.
  for (auto *P = Node; P; P = P->Parent) {
    auto *FD = P->ASTNode.get<FunctionDecl>();
    auto *FT = FD ? FD->getDescribedFunctionTemplate() : nullptr;
    if (!FT)
      continue;
    auto *Params = FT->getTemplateParameters();
    if (Params->getDepth() != Param->getDepth() ||
        Param->getIndex() >= Params->size())
      continue;
    // A positive enable_if_t<is_same_v<T, U>, ...> constrains T to U.
    // Only accept the exact trait, not negations or arbitrary conditions.
    for (auto *P : *Params) {
      auto *Value = dyn_cast<NonTypeTemplateParmDecl>(P);
      auto *Spec = Value ? Value->getType()->getAs<TemplateSpecializationType>()
                         : nullptr;
      auto *Alias = Spec ? Spec->getTemplateName().getAsTemplateDecl() : nullptr;
      if (!Alias || !Alias->isInStdNamespace() || !Alias->getIdentifier() ||
          Alias->getName() != "enable_if_t" || Spec->template_arguments().empty())
        continue;
      auto &Cond = Spec->template_arguments().front();
      if (Cond.getKind() != TemplateArgument::Expression)
        continue;
      auto *Test = dyn_cast<UnresolvedLookupExpr>(
          Cond.getAsExpr()->IgnoreParenImpCasts());
      if (!Test || Test->decls_begin() == Test->decls_end() ||
          Test->template_arguments().size() != 2)
        continue;
      auto *Trait = dyn_cast<VarTemplateDecl>(*Test->decls_begin());
      if (!Trait || !Trait->isInStdNamespace() || Trait->getName() != "is_same_v")
        continue;
      auto &A = Test->template_arguments()[0].getArgument();
      auto &B = Test->template_arguments()[1].getArgument();
      if (A.getKind() == TemplateArgument::Type &&
          B.getKind() == TemplateArgument::Type &&
          FD->getASTContext().hasSameUnqualifiedType(Receiver, A.getAsType()))
        Remember(B.getAsType());
    }
    for (const auto *Decl : FT->redecls()) {
      auto *List = Decl->getTemplateParameters();
      if (Param->getIndex() >= List->size())
        continue;
      auto *D =
          dyn_cast<TemplateTypeParmDecl>(List->getParam(Param->getIndex()));
      if (D && D->hasDefaultArgument() && !D->isInvalidDecl()) {
        Remember(D->getDefaultArgument().getArgument().getAsType());
        break;
      }
    }
    break;
  }
  SmallVector<const CXXRecordDecl *, 4> Contexts;
  for (auto *P = Node; P; P = P->Parent)
    if (auto *Record = P->ASTNode.get<CXXRecordDecl>())
      Contexts.push_back(Record);
  for (auto *P = Owner; P; P = P->getParent())
    if (auto *Record = dyn_cast<CXXRecordDecl>(P))
      Contexts.push_back(Record);
  for (auto *RD : Contexts) {
    auto *CT = RD ? RD->getDescribedClassTemplate() : nullptr;
    if (!CT || Param->getDepth() != CT->getTemplateParameters()->getDepth() ||
        Param->getIndex() >= CT->getTemplateParameters()->size())
      continue;
    if (Param->getDecl() && CT->getTemplateParameters()->getParam(
                                Param->getIndex()) != Param->getDecl())
      continue;
    // A type alias can already bind the parameter, without instantiating
    // the member body (such as the base engine of a random adaptor).
    if (CT->isInStdNamespace()) {
      for (auto *Spec : CT->specializations()) {
        auto &Args = Spec->getTemplateArgs();
        if (Param->getIndex() < Args.size() &&
            Args[Param->getIndex()].getKind() == TemplateArgument::Type)
          Remember(Args[Param->getIndex()].getAsType());
      }
    }
    for (auto *Child : CT->getDeclContext()->decls()) {
      auto *Derived = dyn_cast<ClassTemplateDecl>(Child);
      if (!Derived ||
          !Derived->getTemplatedDecl()->isThisDeclarationADefinition())
        continue;
      for (auto &Base : Derived->getTemplatedDecl()->bases()) {
        auto *Spec = Base.getType()->getAs<TemplateSpecializationType>();
        if (!Spec || !Spec->getTemplateName().getAsTemplateDecl() ||
            Spec->getTemplateName().getAsTemplateDecl()->getCanonicalDecl() !=
                CT->getCanonicalDecl() ||
            Param->getIndex() >= Spec->template_arguments().size())
          continue;
        const auto &Arg = Spec->template_arguments()[Param->getIndex()];
        if (Arg.getKind() != TemplateArgument::Type)
          continue;
        auto *Forwarded = Arg.getAsType()->getAs<TemplateTypeParmType>();
        auto *D = Forwarded ? Forwarded->getDecl() : nullptr;
        if (D && D->hasDefaultArgument())
          Remember(D->getDefaultArgument().getArgument().getAsType());
      }
    }
    break;
  }
}

// Record declarations from the actual standard-library umbrella. A dependent
// requirement denotes a protocol, not a single declaration chosen by spelling.
// These are possible models, never additional definitions of a resolved call.
struct LibraryModel {
  enum Feature : unsigned {
    Iterator = 1,
    Container = 2,
    Allocator = 4,
    Engine = 8,
    Facet = 16,
    String = 32,
    Map = 64,
    SmartPointer = 128,
    Traits = 256,
    Seekable = 512,
    StaticBounds = 1024,
    SequenceFormatter = 2048,
    Floating = 4096,
    Arithmetic = 8192,
    Emplace = 16384,
    Insert = 32768,
    MutableEnd = 65536,
    RValueUnwrap = 131072,
    Seedable = 1u << 18,
    BitVector = 1u << 19,
    BelowBidirectional = 1u << 20,
    RValueSeek = 1u << 21,
    ValueUnwrap = 1u << 22,
    UncheckedRange = 1u << 23,
    FixedView = 1u << 24,
    Reservable = 1u << 25,
    ReferenceStorage = 1u << 26,
    Integral = 1u << 27,
    UnsignedInteger = 1u << 28,
    StandardInteger = 1u << 29,
    StandardUnsignedInteger = 1u << 30
  };
  LocatedSymbol Symbol;
  std::string Owner;
  unsigned Features;
  bool Static, Const;
  RefQualifierKind Ref;
  RefQualifierKind ArgumentRef;
  unsigned MinArgs, MaxArgs;
  unsigned StorageBytes;
  bool SentinelEnd;
};
using ModelMap = llvm::StringMap<std::vector<LibraryModel>>;

// Categories of the concrete type behind a numeric_limits model. They let the
// dependent lookup in a constrained template exclude specializations whose
// type cannot satisfy the written requirement (for example is_unsigned_v or
// the standard random-distribution integer lists).
static unsigned numericClassFeatures(QualType Ty) {
  unsigned F = 0;
  if (Ty->isArithmeticType())
    F |= LibraryModel::Arithmetic;
  if (Ty->isRealFloatingType())
    F |= LibraryModel::Floating;
  if (Ty->isArithmeticType() && !Ty->isRealFloatingType())
    F |= LibraryModel::Integral;
  if (Ty->isUnsignedIntegerType() && !Ty->isBooleanType())
    F |= LibraryModel::UnsignedInteger;
  if (Ty->isArithmeticType() && !Ty->isRealFloatingType() &&
      !Ty->isBooleanType() && !Ty->isAnyCharacterType()) {
    F |= LibraryModel::StandardInteger;
    if (Ty->isUnsignedIntegerType())
      F |= LibraryModel::StandardUnsignedInteger;
  }
  return F;
}

static bool bitVector(const CXXRecordDecl &RD) {
  auto *Spec = dyn_cast<ClassTemplateSpecializationDecl>(&RD);
  if (!Spec || !RD.getIdentifier() || RD.getName() != "vector" ||
      !RD.isInStdNamespace() || !Spec->getTemplateArgs().size())
    return false;
  const auto &Arg = Spec->getTemplateArgs()[0];
  return Arg.getKind() == TemplateArgument::Type &&
         Arg.getAsType()->isBooleanType();
}

// MSVC's flat associative containers explicitly reject vector<bool> as
// a backing sequence. A default vector<T> does not admit this partial
// specialization even when the type of the key or value is dependent.
static bool flatBackingSequence(ParsedAST &AST, const syntax::Token *Name) {
  auto &SM = AST.getSourceManager();
  auto Tokens = AST.getTokens().spelledTokens(SM.getMainFileID());
  if (!Name || Name - Tokens.begin() < 2 || Name[-1].kind() != tok::period)
    return false;
  auto Field = Name[-2].text(SM);
  auto Header = llvm::sys::path::filename(AST.tuPath());
  if (Header == "flat_map")
    return Field == "keys" || Field == "values" || Field == "_Key_cont" ||
           Field == "_Mapped_cont";
  return Header == "flat_set" && (Field == "_Data" || Field == "_Cont");
}

static void indexLibraryModels(ASTContext &Ctx, HeuristicResolver &Resolver,
                               const CXXRecordDecl &RD, ModelMap &Out) {
  auto &SM = Ctx.getSourceManager();
  if (!RD.getIdentifier() || !RD.isThisDeclarationADefinition() ||
      !SM.isInSystemHeader(RD.getLocation()))
    return;
  const auto *Scope = RD.getDeclContext();
  while (Scope && !Scope->isTranslationUnit() && !Scope->isStdNamespace())
    Scope = Scope->getParent();
  if (!Scope || !Scope->isStdNamespace())
    return;
  auto Has = [&](StringRef Name) {
    return !RD.lookup(&Ctx.Idents.get(Name)).empty();
  };
  // A mutable iterator often declares its own aliases but inherits _Seek_to
  // from its const iterator. Likewise, associative containers inherit their
  // range operations. Look through dependent bases only for these checks,
  // keeping the actual declaration (including any hiding) as the F12 target.
  auto HasOperation = [&](StringRef Name, unsigned Args,
                          bool Inherited = false) {
    auto *ID = &Ctx.Idents.get(Name);
    auto Accept = [Args](const NamedDecl *D) {
      auto *FD = D->getUnderlyingDecl()->getAsFunction();
      return FD && !FD->isDeleted() && D->getAccess() == AS_public &&
             acceptsArguments(*FD, Args);
    };
    if (!Inherited || !RD.getNumBases())
      return llvm::any_of(RD.lookup(ID), Accept);
    return !Resolver.lookupDependentName(RD.getDefinition(), ID, Accept)
                .empty();
  };
  unsigned F = 0;
  if (Has("iterator_category") || Has("iterator_concept") ||
      (Has("difference_type") && Has("_Seek_to") && !Has("begin")))
    F |= LibraryModel::Iterator;
  bool Range = HasOperation("begin", 0) && HasOperation("end", 0);
  if (Has("value_type") &&
      (Range ||
       (RD.getNumBases() && Has("allocator_type") &&
        HasOperation("begin", 0, true) && HasOperation("end", 0, true))))
    F |= LibraryModel::Container;
  if (Range) {
    if (HasOperation("_Unchecked_begin", 0) &&
        HasOperation("_Unchecked_end", 0))
      F |= LibraryModel::UncheckedRange;
    // Fixed-size views can expose a static size without a value_type.
    for (const auto *D : RD.lookup(&Ctx.Idents.get("size")))
      if (auto *M = dyn_cast<CXXMethodDecl>(D);
          M && M->isStatic() && M->getAccess() == AS_public &&
          !M->isDeleted() && !M->getMinRequiredArguments() &&
          M->getReturnType()->isIntegerType())
        F |= LibraryModel::FixedView;
  }
  if (F & LibraryModel::Container) {
    if (HasOperation("reserve", 1) && HasOperation("capacity", 0) &&
        HasOperation("max_size", 0))
      F |= LibraryModel::Reservable;
    if (bitVector(RD))
      F |= LibraryModel::BitVector;
    if (HasOperation("emplace", 2))
      F |= LibraryModel::Emplace;
    if (HasOperation("insert", 2))
      F |= LibraryModel::Insert;
    for (auto *D : RD.lookup(&Ctx.Idents.get("end")))
      if (auto *M = dyn_cast<CXXMethodDecl>(D);
          M && !M->isConst() && !M->isDeleted() &&
          M->getAccess() == AS_public && !M->getMinRequiredArguments())
        F |= LibraryModel::MutableEnd;
  }
  if (F & LibraryModel::Iterator) {
    auto Tag = RD.lookup(&Ctx.Idents.get("iterator_concept"));
    if (Tag.empty())
      Tag = RD.lookup(&Ctx.Idents.get("iterator_category"));
    for (auto *D : Tag)
      if (const auto *TD = dyn_cast<TypedefNameDecl>(D))
        if (auto *R = TD->getUnderlyingType()->getAsCXXRecordDecl();
            R && R->getIdentifier() &&
            (R->getName() == "input_iterator_tag" ||
             R->getName() == "forward_iterator_tag"))
          F |= LibraryModel::BelowBidirectional;
    bool HasUnwrap = false, AllValues = true;
    for (auto *D : RD.lookup(&Ctx.Idents.get("_Unwrapped"))) {
      const auto *M = dyn_cast_or_null<CXXMethodDecl>(D->getAsFunction());
      if (!M || M->isDeleted() || M->getAccess() != AS_public ||
          M->getMinRequiredArguments())
        continue;
      HasUnwrap = true;
      AllValues &= !M->getReturnType()->isReferenceType() &&
                   !M->getReturnType()->isUndeducedType();
      if (M->getRefQualifier() == RQ_RValue && !M->isConst())
        F |= LibraryModel::RValueUnwrap;
    }
    if (HasUnwrap && AllValues)
      F |= LibraryModel::ValueUnwrap;
    for (auto *D : RD.lookup(&Ctx.Idents.get("_Seek_to"))) {
      if (auto *M = dyn_cast_or_null<CXXMethodDecl>(D->getAsFunction());
          M && !M->isDeleted() && M->getAccess() == AS_public &&
          M->getNumParams() == 1 &&
          M->getParamDecl(0)->getType()->isRValueReferenceType())
        F |= LibraryModel::RValueSeek;
    }
  }
  if (Has("allocate") && Has("deallocate") && Has("value_type"))
    F |= LibraryModel::Allocator;
  if (Has("result_type") && Has("min") && Has("max"))
    F |= LibraryModel::Engine;
  if ((F & LibraryModel::Engine) && Has("seed"))
    F |= LibraryModel::Seedable;
  if ((F & LibraryModel::Iterator) && HasOperation("_Seek_to", 1, true) &&
      HasOperation("_Unwrapped", 0, true))
    F |= LibraryModel::Seekable;
  if (Has("set_separator") && Has("set_brackets"))
    F |= LibraryModel::SequenceFormatter;
  if (auto *S = dyn_cast<ClassTemplateSpecializationDecl>(&RD);
      S && RD.getName() == "numeric_limits" &&
      S->getTemplateArgs().size() == 1) {
    const auto &Arg = S->getTemplateArgs()[0];
    if (Arg.getKind() == TemplateArgument::Type &&
        Arg.getAsType()->isArithmeticType())
      F |= numericClassFeatures(Arg.getAsType());
  }
  if (F & LibraryModel::Engine)
    for (auto *Min : RD.lookup(&Ctx.Idents.get("min")))
      if (auto *Method = dyn_cast<CXXMethodDecl>(Min);
          Method && Method->isStatic())
        F |= LibraryModel::StaticBounds;
  if (Has("id") && (Has("_Getcat") || Has("char_type")))
    F |= LibraryModel::Facet;
  if (Has("traits_type") && Has("value_type") && Has("data"))
    F |= LibraryModel::String;
  if (Has("key_type") && (Has("find") || Has("mapped_type")))
    F |= LibraryModel::Map;
  if (Has("element_type") && (Has("get") || Has("lock")))
    F |= LibraryModel::SmartPointer;
  if (Has("char_type") && Has("int_type") && Has("eq_int_type"))
    F |= LibraryModel::Traits;

  // Some storage specializations require a reference payload (atomic_ref).
  // Matching the width alone would also offer them for ordinary atomics.
  unsigned StorageBytes = 0;
  if (RD.getName() == "_Atomic_storage")
    if (auto *Spec = dyn_cast<ClassTemplateSpecializationDecl>(&RD);
        Spec && Spec->getTemplateArgs().size() == 2) {
      const auto &Payload = Spec->getTemplateArgs()[0];
      if (Payload.getKind() == TemplateArgument::Type &&
          Payload.getAsType()->isReferenceType())
        F |= LibraryModel::ReferenceStorage;
      const auto &Size = Spec->getTemplateArgs()[1];
      if (Size.getKind() == TemplateArgument::Integral)
        StorageBytes = Size.getAsIntegral().getLimitedValue();
    }

  auto Add = [&](const NamedDecl *ND) {
    if (!ND || !ND->getIdentifier() || ND->isInvalidDecl() || ND->isImplicit())
      return;
    auto Name = ND->getName();
    // A using declaration imports the primary implementation. It is not
    // a distinct overload of the character traits operation.
    if ((F & LibraryModel::Traits) &&
        isa<UsingDecl, UnresolvedUsingValueDecl, UsingShadowDecl>(ND))
      return;
    if (!Name.starts_with("_On_") &&
        !llvm::StringSwitch<bool>(Name)
             .Cases({"digits",
                     "epsilon",
                     "space",
                     "char_type",
                     "traits_type",
                     "rep",
                     "period",
                     "rank",
                     "rank_dynamic",
                     "extent",
                     "extents",
                     "iterator",
                     "reserve",
                     "destroy",
                     "is",
                     "narrow",
                     "widen",
                     "tolower",
                     "cbegin",
                     "cend",
                     "clear",
                     "index",
                     "_Storage",
                     "load",
                     "store",
                     "exchange",
                     "lock",
                     "unlock",
                     "try_lock",
                     "try_lock_for",
                     "try_lock_until",
                     "notify_one",
                     "notify_all",
                     "wait",
                     "seed",
                     "compare_exchange_strong",
                     "error_type",
                     "propagate_on_container_copy_assignment",
                     "propagate_on_container_move_assignment",
                     "propagate_on_container_swap",
                     "is_always_equal",
                     "_Unwrap_when_unverified",
                     "_Block_size",
                     "construct",
                     "index_type",
                     "data_handle_type",
                     "is_always_unique",
                     "is_always_exhaustive",
                     "is_always_strided"},
                    true)
             .Cases({"value_type", "difference_type", "element_type",
                     "iterator_concept", "iterator_category", "pointer",
                     "reference", "allocator_type", "size_type", "key_type",
                     "mapped_type", "type", "is_transparent"},
                    true)
             .Cases({"allocate",
                     "deallocate",
                     "_Allocate",
                     "_Allocate_aligned",
                     "to_address",
                     "size",
                     "data",
                     "begin",
                     "end",
                     "_Unchecked_begin",
                     "_Unchecked_end",
                     "_Unwrapped",
                     "_Seek_to",
                     "_Verify_offset",
                     "_Verify_range",
                     "result_type",
                     "min",
                     "max",
                     "id",
                     "_Getcat",
                     "_Construct_from",
                     "_Assign_from",
                     "parse",
                     "format",
                     "base",
                     "_Threadpool_callback"},
                    true)
             .Cases({"value",       "badbit",       "goodbit", "failbit",
                     "eofbit",      "adjustfield",  "left",    "ok",
                     "_Extract",    "_Extractable", "_Multi",  "_Ref",
                     "_Kfn",        "eq_int_type",  "eof",     "to_char_type",
                     "to_int_type", "length",       "copy",    "assign",
                     "eq"},
                    true)
             .Default(false))
      return;
    auto *M = dyn_cast<CXXMethodDecl>(ND);
    if (M && M->isDeleted())
      return;
    if (M)
      if (auto *Def = getDefinition(ND))
        ND = Def;
    auto L = nameLocation(*ND, SM);
    if (!L.isFileID())
      return;
    bool Fixed = M && !M->isVariadic() &&
                 !llvm::any_of(M->parameters(), [](const ParmVarDecl *P) {
                   return P->isParameterPack();
                 });
    RefQualifierKind ArgumentRef = RQ_None;
    if (Name == "_Seek_to" && M && M->getNumParams() == 1) {
      auto Arg = M->getParamDecl(0)->getType();
      if (Arg->isLValueReferenceType())
        ArgumentRef = RQ_LValue;
      else if (Arg->isRValueReferenceType())
        ArgumentRef = RQ_RValue;
    }
    bool SentinelEnd = false;
    if (Name == "_Verify_range")
      if (auto *FD = ND->getAsFunction(); FD && FD->getNumParams() == 2)
        if (auto *End = objectTemplate(FD->getParamDecl(1)->getType()))
          SentinelEnd = End->isInStdNamespace() && End->getIdentifier() &&
                        End->getName() == "move_sentinel";
    if (auto Loc = makeLocation(Ctx, L, SM.getFilename(L)))
      Out[Name].push_back({{Name.str(), *Loc, std::nullopt, getSymbolID(ND)},
                           RD.getName().str(),
                           F,
                           M ? M->isStatic() : isa<VarDecl>(ND),
                           M && M->isConst(),
                           M ? M->getRefQualifier() : RQ_None,
                           ArgumentRef,
                           M ? M->getMinRequiredArguments() : 0,
                           Fixed ? M->getNumParams() : ~0u,
                           StorageBytes, SentinelEnd});
  };
  for (auto *Child : RD.decls()) {
    if (auto *TD = dyn_cast<TemplateDecl>(Child))
      Child = TD->getTemplatedDecl();
    if (!Child)
      continue;
    if (auto *E = dyn_cast<EnumDecl>(Child)) {
      if (!E->isScoped())
        for (auto *V : E->enumerators())
          Add(V);
    } else if (auto *Friend = dyn_cast<FriendDecl>(Child)) {
      auto *D = Friend->getFriendDecl();
      if (auto *FT = dyn_cast_or_null<FunctionTemplateDecl>(D))
        D = FT->getTemplatedDecl();
      Add(D);
    } else if (Child->getAccess() == AS_public) {
      Add(dyn_cast<NamedDecl>(Child));
    }
  }
}

// No AST pointers or temporary compiler instances may escape the index task.
struct LibraryEvidence {
  ModelMap Models;
  llvm::StringMap<LocatedSymbol> CFunctions;
  struct Method {
    LocatedSymbol Target;
    unsigned Min, Max;
    bool Const, Volatile, Static;
  };
  using Parameter = std::pair<SymbolID, unsigned>;
  std::map<Parameter, std::set<SymbolID>> Arguments;
  // Aliases inherited from a standard provider not included by the file
  // being edited, e.g. typename basic_ostream<C>::facet_type.
  std::map<SymbolID, llvm::StringMap<SymbolID>> Aliases;
  std::map<SymbolID, std::vector<SymbolID>> Bases;
  std::map<SymbolID, std::set<SymbolID>> ExplicitSpecializations;
  std::map<SymbolID, llvm::StringMap<std::vector<Method>>> Members;
  std::vector<std::string> Roots;
};

std::shared_ptr<const LibraryEvidence>
collectLibraryEvidence(ASTContext &Ctx, llvm::ArrayRef<std::string> Roots) {
  auto Result = std::make_shared<LibraryEvidence>();
  Result->Roots.assign(Roots.begin(), Roots.end());
  auto &SM = Ctx.getSourceManager();
  HeuristicResolver Resolver(Ctx);
  llvm::SmallPtrSet<const CXXRecordDecl *, 32> Used;
  auto Record = [&](const FunctionDecl *FD, unsigned I, QualType T) {
    if (T.isNull() || !FD->isInStdNamespace() || I >= FD->getNumParams() ||
        !FD->getParamDecl(I)
             ->getType()
             .getNonReferenceType()
             ->isTemplateTypeParmType())
      return;
    auto *RD = dyn_cast_or_null<CXXRecordDecl>(
        Resolver.resolveTypeToTagDecl(T.getNonReferenceType()));
    if (!RD || !RD->getIdentifier() || !RD->isInStdNamespace() ||
        !(RD = RD->getDefinition()))
      return;
    SymbolID Callee = getSymbolID(FD), Owner = getSymbolID(RD);
    if (!Callee || !Owner)
      return;
    Result->Arguments[{Callee, I}].insert(Owner);
    Used.insert(RD);
    // A forwarding caller taking Container<T, Alloc> does not distinguish
    // the primary from a partial specialization such as vector<bool, Alloc>.
    // Don't generalize calls with fixed arguments or constrained type shapes.
    const auto *CT = RD->getDescribedClassTemplate();
    const auto *Spec =
        T.getNonReferenceType()->getAs<TemplateSpecializationType>();
    if (!CT || !Spec ||
        !llvm::all_of(Spec->template_arguments(),
                      [](const TemplateArgument &A) {
                        return A.getKind() == TemplateArgument::Type &&
                               A.getAsType()->isTemplateTypeParmType() &&
                               !A.getAsType().hasQualifiers();
                      }))
      return;
    SmallVector<ClassTemplatePartialSpecializationDecl *> Parts;
    CT->getPartialSpecializations(Parts);
    for (auto *Part : Parts)
      if (auto *Def = Part->getDefinition(); Def && !Def->isInvalidDecl()) {
        Result->Arguments[{Callee, I}].insert(getSymbolID(Def));
        Used.insert(Def);
      }
  };
  auto Scan = [&](auto &&Self, const Stmt *S) -> void {
    if (!S)
      return;
    if (auto *Call = dyn_cast<CallExpr>(S)) {
      auto *Lookup = dyn_cast<UnresolvedLookupExpr>(
          Call->getCallee()->IgnoreParenImpCasts());
      if (Lookup && Lookup->getNumDecls() == 1) {
        if (auto *FT = dyn_cast<FunctionTemplateDecl>(
                (*Lookup->decls_begin())->getUnderlyingDecl())) {
          auto *FD = FT->getTemplatedDecl();
          if (Call->getNumArgs() >= FD->getMinRequiredArguments() &&
              Call->getNumArgs() <= FD->getNumParams())
            for (unsigned I = 0; I < Call->getNumArgs(); ++I)
              Record(FD, I, Call->getArg(I)->getType());
        }
      }
    }
    for (auto *Child : S->children())
      Self(Self, Child);
  };
  auto Visit = [&](auto &&Self, const Decl *D) -> void {
    if (!D || D->isImplicit() || D->isInvalidDecl())
      return;
    if (auto *FT = dyn_cast<FunctionTemplateDecl>(D)) {
      for (auto *Spec : FT->specializations())
        for (unsigned I = 0; I < Spec->getNumParams(); ++I)
          Record(FT->getTemplatedDecl(), I, Spec->getParamDecl(I)->getType());
    }
    if (auto *TD = dyn_cast<TemplateDecl>(D))
      D = TD->getTemplatedDecl();
    if (!D || D->isInvalidDecl())
      return;
    if (auto *RD = dyn_cast<CXXRecordDecl>(D))
      indexLibraryModels(Ctx, Resolver, *RD, Result->Models);
    if (auto *RD = dyn_cast<CXXRecordDecl>(D);
        RD && RD->isThisDeclarationADefinition() && RD->isInStdNamespace() &&
        RD->getIdentifier() && !RD->getName().starts_with("_") &&
        !isa<ClassTemplateSpecializationDecl>(RD)) {
      auto Owner = getSymbolID(RD);
      for (auto &B : RD->bases())
        if (auto *Parent = Resolver.resolveTypeToTagDecl(B.getType()))
          if (B.getAccessSpecifier() == AS_public && Parent->isInStdNamespace())
            Result->Bases[Owner].push_back(getSymbolID(Parent));
      for (auto *Child : RD->decls()) {
        auto *Alias = dyn_cast<TypedefNameDecl>(Child);
        if (!Alias || !Alias->getIdentifier() ||
            Alias->getAccess() != AS_public || Alias->isInvalidDecl())
          continue;
        auto *Target = dyn_cast_or_null<CXXRecordDecl>(
            Resolver.resolveTypeToTagDecl(Alias->getUnderlyingType()));
        if (!Target || !Target->isInStdNamespace() ||
            !(Target = Target->getDefinition()))
          continue;
        Result->Aliases[Owner].try_emplace(Alias->getName(),
                                           getSymbolID(Target));
        Used.insert(Target);
        if (Alias->getUnderlyingType()->isDependentType())
          if (auto *CT = Target->getDescribedClassTemplate())
            for (auto *Spec : CT->specializations()) {
              if (Spec->getSpecializationKind() != TSK_ExplicitSpecialization ||
                  !Spec->getDefinition())
                continue;
              Result->ExplicitSpecializations[getSymbolID(Target)].insert(
                  getSymbolID(Spec));
              Used.insert(Spec->getDefinition());
            }
      }
    }
    if (auto *F = dyn_cast<FunctionDecl>(D)) {
      // CRT annotations can name a C API declared in a different SDK root.
      // The UCRT also declares static inline functions inside extern "C".
      if (F->getIdentifier() && !F->isImplicit() &&
          (F->isExternC() ||
           (F->isInExternCContext() && F->getStorageClass() == SC_Static &&
            F->isInlined())) &&
          F->getDeclContext()->getRedeclContext()->isTranslationUnit() &&
          F->getLocation().isFileID() &&
          Ctx.getSourceManager().isInSystemHeader(F->getLocation())) {
        auto L = F->getLocation();
        if (auto Loc =
                makeLocation(Ctx, L, Ctx.getSourceManager().getFilename(L)))
          Result->CFunctions.try_emplace(
              F->getName(), LocatedSymbol{F->getNameAsString(), *Loc,
                                          std::nullopt, getSymbolID(F)});
      }
      if (F->doesThisDeclarationHaveABody() && F->isInStdNamespace())
        Scan(Scan, F->getBody());
    } else if (isa<NamespaceDecl, LinkageSpecDecl, CXXRecordDecl, ExportDecl>(
                   D)) {
      for (auto *Child : cast<DeclContext>(D)->decls())
        Self(Self, Child);
    }
  };
  for (auto *D : Ctx.getTranslationUnitDecl()->decls())
    Visit(Visit, D);
  SmallVector<const CXXRecordDecl *, 32> Pending(Used.begin(), Used.end());
  while (!Pending.empty()) {
    auto *RD = Pending.pop_back_val();
    auto ID = getSymbolID(RD);
    auto &Members = Result->Members[ID];
    for (const auto &B : RD->bases()) {
      if (B.getAccessSpecifier() != AS_public)
        continue;
      auto *Parent = dyn_cast_or_null<CXXRecordDecl>(
          Resolver.resolveTypeToTagDecl(B.getType()));
      if (!Parent || !Parent->isInStdNamespace() ||
          !(Parent = Parent->getDefinition()))
        continue;
      auto &Bases = Result->Bases[ID];
      auto BaseID = getSymbolID(Parent);
      if (!llvm::is_contained(Bases, BaseID))
        Bases.push_back(BaseID);
      if (Used.insert(Parent).second)
        Pending.push_back(Parent);
    }
    for (auto *Child : RD->decls()) {
      if (auto *FT = dyn_cast<FunctionTemplateDecl>(Child))
        Child = FT->getTemplatedDecl();
      auto *M = dyn_cast<CXXMethodDecl>(Child);
      if (!M || !M->getIdentifier() || M->isImplicit() || M->isInvalidDecl())
        continue;
      // A declaration in the derived class hides the base overload set
      // even if the new method is private or deleted.
      auto &Overloads = Members[M->getName()];
      if (M->isDeleted() || M->getAccess() != AS_public)
        continue;
      auto L = nameLocation(*M, SM);
      if (!L.isFileID())
        continue;
      auto Loc = makeLocation(Ctx, L, SM.getFilename(L));
      if (!Loc)
        continue;
      Overloads.push_back(
          {{M->getNameAsString(), *Loc, std::nullopt, getSymbolID(M)},
           M->getMinRequiredArguments(),
           M->getNumParams(),
           M->isConst(),
           M->isVolatile(),
           M->isStatic()});
    }
  }
  vlog("Collected stdlib argument types for {0} parameters and {1} records",
       Result->Arguments.size(), Result->Members.size());
  return Result;
}

// In a dependent function, array[i](...) may still have a known result type.
// Follow the declared function pointer and the iterator aliases instead of
// guessing a receiver from every type with a same-named method.
static std::vector<LocatedSymbol>
functionArrayMember(ParsedAST &AST, const CXXDependentScopeMemberExpr &Member) {
  if (Member.isImplicitAccess() || Member.isArrow())
    return {};
  auto *Base = dyn_cast<DeclRefExpr>(Member.getBase()->IgnoreParenImpCasts());
  auto *Var = Base ? dyn_cast<VarDecl>(Base->getDecl()) : nullptr;
  if (!Var || !Var->hasInit() || !Var->getType()->getContainedAutoType())
    return {};
  auto *Call = dyn_cast<CallExpr>(Var->getInit()->IgnoreParenImpCasts());
  auto *Sub = Call ? dyn_cast<ArraySubscriptExpr>(
                         Call->getCallee()->IgnoreParenImpCasts())
                   : nullptr;
  if (!Sub)
    return {};
  const auto *Table = Sub->getBase()->IgnoreParenImpCasts();
  auto &Ctx = AST.getASTContext();
  auto *Resolver = AST.getHeuristicResolver();
  QualType Ty = Table->getType();
  if (!Ty->isArrayType()) {
    Ty = Resolver->resolveExprToType(Table);
    if (Ty.isNull())
      return {};
  }
  const auto *Arr = Ctx.getAsArrayType(Ty);
  if (!Arr || !Arr->getElementType()->isFunctionPointerType())
    return {};
  Ty = Arr->getElementType()
           ->getPointeeType()
           ->castAs<FunctionType>()
           ->getReturnType();
  // Dependent type aliases may form a chain (Context::iterator,
  // Window<T>::const_iterator, Iterator<T>).
  llvm::SmallPtrSet<const Type *, 4> Seen;
  while (!Ty.isNull() && Seen.insert(Ty.getTypePtr()).second) {
    auto *Alias = Ty->getAs<DependentNameType>();
    if (!Alias)
      break;
    auto Decls = Resolver->resolveDependentNameType(Alias);
    if (Decls.size() != 1)
      return {};
    auto *TD = dyn_cast<TypedefNameDecl>(Decls.front()->getUnderlyingDecl());
    if (!TD)
      return {};
    Ty = TD->getUnderlyingType();
  }
  if (Ty.isNull())
    return {};
  auto *RD = dyn_cast_or_null<CXXRecordDecl>(
      Resolver->resolveTypeToTagDecl(Ty.getNonReferenceType()));
  if (!RD || !RD->hasDefinition())
    return {};
  HeuristicResolver Lookup(Ctx);
  auto Matches = Lookup.lookupDependentName(
      RD->getDefinition(), Member.getMember(), [](const NamedDecl *D) {
        return isa<CXXMethodDecl, FunctionTemplateDecl>(D);
      });
  if (Matches.size() != 1)
    return {};
  return navigationCandidates(AST, Matches);
}

// Qualified calls can still be unresolved overload sets before substitution.
static const Expr *stdUnaryArgument(const Expr *E, StringRef Name) {
  auto *Call = dyn_cast<CallExpr>(E->IgnoreParenImpCasts());
  if (!Call || Call->getNumArgs() != 1)
    return nullptr;
  if (const auto *FD = Call->getDirectCallee())
    return FD->getIdentifier() && FD->getName() == Name &&
                   FD->isInStdNamespace()
               ? Call->getArg(0)
               : nullptr;
  auto *Lookup =
      dyn_cast<UnresolvedLookupExpr>(Call->getCallee()->IgnoreParenImpCasts());
  if (!Lookup || Lookup->requiresADL() || !Lookup->getName().isIdentifier() ||
      Lookup->getName().getAsString() != Name || !Lookup->getNumDecls() ||
      !llvm::all_of(Lookup->decls(), [](const NamedDecl *D) {
        return D->getUnderlyingDecl()->isInStdNamespace();
      }))
    return nullptr;
  return Call->getArg(0);
}

static const Expr *movedObject(const Expr *E) {
  auto *Arg = stdUnaryArgument(E, "move");
  return Arg && !Arg->getType().getNonReferenceType().isConstQualified()
             ? Arg->IgnoreParenImpCasts()
             : nullptr;
}

// The enclosing call may still be dependent even when the inner accessor
// fixes the argument category. Do not choose between overloads if possible
// accessors disagree or if the receiver could be forwarded either way.
enum class SeekArgument { Unknown, LValue, RValue, Unwrapped };
static SeekArgument seekArgument(ParsedAST &AST, const CallExpr &Call) {
  if (Call.getNumArgs() != 1)
    return SeekArgument::Unknown;
  const auto *Arg = Call.getArg(0)->IgnoreParenImpCasts();
  if (!Arg->isTypeDependent())
    return Arg->isLValue() ? SeekArgument::LValue : SeekArgument::RValue;
  const auto *Inner = dyn_cast<CallExpr>(Arg);
  if (!Inner || Inner->getNumArgs())
    return SeekArgument::Unknown;
  auto *Member = dyn_cast<CXXDependentScopeMemberExpr>(
      Inner->getCallee()->IgnoreParenImpCasts());
  if (!Member || Member->isImplicitAccess() || Member->isArrow())
    return SeekArgument::Unknown;
  auto *Obj = Member->getBase()->IgnoreParenImpCasts();
  const auto *Moved = movedObject(Obj);
  auto *Ref = dyn_cast<DeclRefExpr>(Moved ? Moved : Obj);
  if (!Ref)
    return Member->getMember().getAsString() == "_Unwrapped" &&
                   stdUnaryArgument(Obj, "forward")
               ? SeekArgument::Unwrapped
               : SeekArgument::Unknown;
  auto Ty = Ref->getDecl()->getType().getNonReferenceType();
  const auto *RD = dyn_cast_or_null<CXXRecordDecl>(
      AST.getHeuristicResolver()->resolveTypeToTagDecl(Ty));
  if (!RD || !RD->hasDefinition())
    return SeekArgument::Unknown;
  SeekArgument Result = SeekArgument::Unknown;
  for (auto *D : RD->getDefinition()->lookup(Member->getMember())) {
    auto *M = dyn_cast_or_null<CXXMethodDecl>(D->getAsFunction());
    if (!M || M->isDeleted() || M->getMinRequiredArguments() ||
        (Ty.isConstQualified() && !M->isConst()) ||
        (!Moved && M->getRefQualifier() == RQ_RValue) ||
        (Moved && M->getRefQualifier() == RQ_LValue && !M->isConst()))
      continue;
    // A const & accessor is a fallback for rvalues. Prefer a matching &&
    // accessor irrespective of declaration order.
    auto Ret = M->getReturnType();
    if (Ret->isUndeducedType() ||
        (Ret.getNonReferenceType().isConstQualified() &&
         !Ret->isLValueReferenceType()))
      return SeekArgument::Unknown;
    auto Kind = Ret->isLValueReferenceType() ? SeekArgument::LValue
                                             : SeekArgument::RValue;
    if (Moved && M->getRefQualifier() == RQ_RValue && !M->isConst())
      return Kind;
    if (Result != SeekArgument::Unknown && Result != Kind)
      return SeekArgument::Unknown;
    Result = Kind;
  }
  return Result;
}

// Look up witnesses for a dependent requirement in the already parsed SDK.
// Never use this table for a user declaration, or for a nondependent receiver.
static std::optional<unsigned> atomicWidth(ParsedAST &AST, const Expr *Base);

// Find the qualifier before '::', including when preprocessing erased a
// template-id inside an assertion. Keep the original token on failure.
static const syntax::Token *qualifierToken(const syntax::Token *Begin,
                                           const syntax::Token *Last) {
  if (Last->kind() != tok::greater && Last->kind() != tok::greatergreater)
    return Last;
  unsigned Depth = 0;
  for (auto *Q = Last; Q != Begin; --Q) {
    if (Q->kind() == tok::greater)
      ++Depth;
    else if (Q->kind() == tok::greatergreater)
      Depth += 2;
    else if (Q->kind() == tok::less && --Depth == 0)
      return Q - 1;
  }
  return Last;
}

// The using declaration in an associative container reintroduces both
// the range and initializer-list overloads. In particular, a dependent
// iterator pair does not make the first argument a position hint.
static std::vector<LocatedSymbol>
inheritedInsert(ParsedAST &AST, const SpelledWord &W) {
  auto &Ctx = AST.getASTContext();
  auto Begin = AST.getSourceManager().getFileOffset(W.Location);
  auto Tree = SelectionTree::createRight(Ctx, AST.getTokens(), Begin,
                                         Begin + W.SpelledToken->length());
  auto *N = Tree.commonAncestor();
  auto *Call = N && N->Parent ? N->Parent->ASTNode.get<CallExpr>() : nullptr;
  if (!Call || !Call->isTypeDependent() ||
      Call->getCallee()->IgnoreParenImpCasts() != N->ASTNode.get<Expr>() ||
      (Call->getNumArgs() != 1 && Call->getNumArgs() != 2))
    return {};
  auto Arg = Call->getArg(0)->getType().getNonReferenceType();
  bool Range = Call->getNumArgs() == 2;
  auto IsList = [](QualType T) {
    auto *CT = objectTemplate(T.getNonReferenceType());
    return CT && CT->isInStdNamespace() && CT->getIdentifier() &&
           CT->getName() == "initializer_list";
  };
  if (Range ? (!Arg->isTemplateTypeParmType() ||
               !Ctx.hasSameUnqualifiedType(Arg, Call->getArg(1)->getType()))
            : !IsList(Arg))
    return {};
  const CXXRecordDecl *Class = nullptr;
  for (auto *P = N; P; P = P->Parent)
    if (auto *F = P->ASTNode.get<FunctionDecl>()) {
      Class = dyn_cast<CXXRecordDecl>(F->getDeclContext());
      break;
    }
  if (!Class || !Class->isInStdNamespace() || Class->getNumBases() != 1)
    return {};
  auto Name = &Ctx.Idents.get(W.Text);
  if (!llvm::any_of(Class->lookup(Name), [](const NamedDecl *D) {
        return isa<UnresolvedUsingValueDecl>(D);
      }))
    return {};
  auto *CT = objectTemplate(Class->bases_begin()->getType());
  if (!CT || !CT->getTemplatedDecl()->getDefinition())
    return {};
  SmallVector<const NamedDecl *, 2> Found;
  for (auto *D : CT->getTemplatedDecl()->getDefinition()->lookup(Name)) {
    auto *F = D->getAsFunction();
    if (!F || F->isDeleted() || F->getNumParams() != Call->getNumArgs())
      continue;
    auto First = F->getParamDecl(0)->getType();
    if (Range ? (First->isTemplateTypeParmType() &&
                 Ctx.hasSameType(First, F->getParamDecl(1)->getType()))
              : IsList(First))
      Found.push_back(F);
  }
  return Found.size() == 1 ? navigationCandidates(AST, Found)
                           : std::vector<LocatedSymbol>();
}

// An explicit base alias constrains lookup even if its template arguments
// are unknown. Do not search unrelated record types for the same member.
static std::vector<LocatedSymbol>
qualifiedBaseCall(ParsedAST &AST, const SpelledWord &W,
                  const syntax::Token &Qualifier) {
  auto &SM = AST.getSourceManager();
  auto &Ctx = AST.getASTContext();
  auto Begin = SM.getFileOffset(W.Location);
  auto Tree = SelectionTree::createRight(Ctx, AST.getTokens(), Begin,
                                         Begin + W.SpelledToken->length());
  auto *N = Tree.commonAncestor();
  const CXXMethodDecl *Method = nullptr;
  const CallExpr *Call = nullptr;
  for (auto *P = N; P; P = P->Parent) {
    if (!Call)
      Call = P->ASTNode.get<CallExpr>();
    if (auto *F = P->ASTNode.get<FunctionDecl>()) {
      Method = dyn_cast<CXXMethodDecl>(F);
      break;
    }
  }
  if (!Method || !Call || !Method->isImplicitObjectMemberFunction() ||
      !Method->getParent()->isInStdNamespace() ||
      Call->getCallee()->IgnoreParenImpCasts()->getEndLoc() != W.Location)
    return {};
  auto *Outer = Method->getParent();
  auto Aliases = Outer->lookup(&Ctx.Idents.get(Qualifier.text(SM)));
  if (!Aliases.isSingleResult())
    return {};
  auto *Alias = dyn_cast<TypedefNameDecl>(*Aliases.begin());
  if (!Alias)
    return {};
  auto Type = Alias->getUnderlyingType();
  auto *HR = AST.getHeuristicResolver();
  auto *Base = dyn_cast_or_null<CXXRecordDecl>(HR->resolveTypeToTagDecl(Type));
  if (!llvm::any_of(Outer->bases(), [&](const CXXBaseSpecifier &B) {
        return Ctx.hasSameUnqualifiedType(B.getType(), Type);
      }))
    return {};
  const ClassTemplateDecl *Family = objectTemplate(Type);
  if (!Base && !Family)
    return {};
  SmallVector<const NamedDecl *, 4> Matches;
  auto Lookup = [&](const CXXRecordDecl *R) {
    SmallVector<const CXXMethodDecl *, 4> Methods;
    for (auto *D : R->lookup(&Ctx.Idents.get(W.Text))) {
      auto *M = dyn_cast_or_null<CXXMethodDecl>(D->getAsFunction());
      if (!M || M->isDeleted() || !M->isImplicitObjectMemberFunction() ||
          !acceptsArguments(*M, Call->getNumArgs()) ||
          (Method->isConst() && !M->isConst()))
        continue;
      Methods.push_back(M);
    }
    for (auto *M : Methods) {
      // These member swaps take the very same derived object as their
      // receiver and argument. Prefer mutable access when both allow it.
      if (M->isConst() && !Method->isConst() &&
          llvm::any_of(Methods, [](auto *Other) { return !Other->isConst(); }))
        continue;
      Matches.push_back(M);
    }
  };
  if (Base && Base->getDefinition())
    Lookup(Base->getDefinition());
  // For a recursively shrinking pack the primary can be incomplete.
  // Both the recursive partial and the explicit empty base are reachable.
  if (Family && Type->isDependentType() &&
      Family->getTemplateParameters()->size() == 1 &&
      Family->getTemplateParameters()->getParam(0)->isParameterPack()) {
    SmallVector<ClassTemplatePartialSpecializationDecl *, 4> Specs;
    Family->getPartialSpecializations(Specs);
    for (auto *S : Specs)
      if (S->getDefinition())
        Lookup(S->getDefinition());
    for (auto *S : Family->specializations())
      if (S->getSpecializationKind() == TSK_ExplicitSpecialization &&
          S->getDefinition() && S->getTemplateArgs().size() == 1 &&
          S->getTemplateArgs()[0].getKind() == TemplateArgument::Pack &&
          !S->getTemplateArgs()[0].pack_size())
        Lookup(S->getDefinition());
  }
  return navigationCandidates(AST, Matches);
}

// Empty-base optimization is selected only at instantiation. Returning the
// primary alone drops the implementation used for stateful allocators,
// deleters and predicates. Rank the cv pair inside each representation.
static std::vector<LocatedSymbol>
compressedPairAccess(ParsedAST &AST, const SpelledWord &W) {
  auto &SM = AST.getSourceManager();
  auto &Ctx = AST.getASTContext();
  auto Begin = SM.getFileOffset(W.Location);
  auto Tree = SelectionTree::createRight(Ctx, AST.getTokens(), Begin,
                                         Begin + W.SpelledToken->length());
  auto *N = Tree.commonAncestor();
  auto *M = N ? N->ASTNode.get<CXXDependentScopeMemberExpr>() : nullptr;
  if (!M || M->isImplicitAccess() || M->isArrow() ||
      M->getMemberLoc() != W.Location)
    return {};
  const CXXMethodDecl *Method = nullptr;
  for (auto *P = N; P; P = P->Parent)
    if (auto *F = P->ASTNode.get<FunctionDecl>()) {
      Method = dyn_cast<CXXMethodDecl>(F);
      break;
    }
  if (!Method || !Method->getParent()->isInStdNamespace())
    return {};
  auto *PairID = &Ctx.Idents.get("_Compressed_pair");
  auto *PairField = &Ctx.Idents.get("_Mypair");
  auto *SecondField = &Ctx.Idents.get("_Myval2");
  const Expr *Object = M->getBase()->IgnoreParenImpCasts();
  auto Const = objectConst(Object, false, N, AST);
  // A dependent nested member or a local reference to the second
  // component can lose its written type. Follow only the actual fields.
  auto Field = [](const Expr *E) -> const IdentifierInfo * {
    if (auto *ME = dyn_cast<MemberExpr>(E))
      return ME->getMemberDecl()->getIdentifier();
    if (auto *ME = dyn_cast<CXXDependentScopeMemberExpr>(E))
      return ME->getMember().getAsIdentifierInfo();
    return nullptr;
  };
  auto Parent = [](const Expr *E) -> const Expr * {
    if (auto *ME = dyn_cast<MemberExpr>(E))
      return ME->getBase()->IgnoreParenImpCasts();
    if (auto *ME = dyn_cast<CXXDependentScopeMemberExpr>(E))
      if (!ME->isImplicitAccess())
        return ME->getBase()->IgnoreParenImpCasts();
    return nullptr;
  };
  if (auto *DR = dyn_cast<DeclRefExpr>(Object))
    if (auto *V = dyn_cast<VarDecl>(DR->getDecl());
        V && V->hasInit() && V->getType()->isReferenceType())
      Object = V->getInit()->IgnoreParenImpCasts();
  if (Field(Object) == SecondField)
    Object = Parent(Object);
  if (!Object || Field(Object) != PairField)
    return {};
  if (!Const)
    Const = objectConst(Object, false, N, AST);
  if (!Const && !Method->isVolatile() && Method->isImplicitObjectMemberFunction())
    Const = Method->isConst();
  if (!Const)
    return {};
  auto *Std = Method->getParent()->getDeclContext();
  while (Std && !Std->isStdNamespace())
    Std = Std->getParent();
  if (!Std)
    return {};
  auto Pairs = Std->lookup(PairID);
  if (!Pairs.isSingleResult())
    return {};
  auto *CT = dyn_cast<ClassTemplateDecl>(*Pairs.begin());
  if (!CT)
    return {};
  SmallVector<const NamedDecl *, 4> Found;
  auto Add = [&](const CXXRecordDecl *RD) {
    if (!RD || !(RD = RD->getDefinition()))
      return;
    for (auto *D : RD->lookup(&Ctx.Idents.get(W.Text)))
      if (auto *Get = dyn_cast<CXXMethodDecl>(D);
          Get && !Get->isStatic() && !Get->isDeleted() &&
          Get->getNumParams() == 0 && Get->isConst() == *Const)
        Found.push_back(Get);
  };
  Add(CT->getTemplatedDecl());
  SmallVector<ClassTemplatePartialSpecializationDecl *, 4> Specs;
  CT->getPartialSpecializations(Specs);
  for (auto *S : Specs)
    Add(S);
  return navigationCandidates(AST, Found);
}

static std::vector<LocatedSymbol> libraryRequirement(ParsedAST &AST,
                                                     const SpelledWord &W) {
  using Model = LibraryModel;
  if (!AST.Library || !W.SpelledToken || !W.LikelyIdentifier)
    return {};
  const auto &Lib = *AST.Library;
  auto &SM = AST.getSourceManager();
  auto Tokens = AST.getTokens().spelledTokens(SM.getMainFileID());
  auto *T = W.SpelledToken;
  if (T - Tokens.begin() < 2)
    return {};
  if (W.Text == "insert" && T + 1 < Tokens.end() &&
      T[1].kind() == tok::l_paren && T[-1].kind() != tok::period &&
      T[-1].kind() != tok::arrow && T[-1].kind() != tok::coloncolon &&
      systemHeader(AST))
    if (auto Targets = inheritedInsert(AST, W); !Targets.empty())
      return Targets;
  if (T[-1].kind() == tok::coloncolon && T[-2].kind() == tok::identifier &&
      (W.Text == "swap" || W.Text == "_Swap") && systemHeader(AST))
    if (auto Targets = qualifiedBaseCall(AST, W, T[-2]); !Targets.empty())
      return Targets;
  if (W.Text == "_Get_first" && T[-1].kind() == tok::period &&
      T + 2 < Tokens.end() && T[1].kind() == tok::l_paren &&
      T[2].kind() == tok::r_paren && systemHeader(AST))
    if (auto Targets = compressedPairAccess(AST, W); !Targets.empty())
      return Targets;
  // For x->field->method, a uniquely typed field in this header is stronger
  // evidence than a same-name method on x or on another example type.
  if (T - Tokens.begin() >= 3 && T[-1].kind() == tok::arrow &&
      T[-2].kind() == tok::identifier && T[-3].kind() == tok::arrow &&
      T[-2].text(SM).starts_with("_") && T->text(SM).starts_with("_") &&
      W.ExpandedToken && systemHeader(AST)) {
    if (!AST.VisibleMembers)
      collectVisibleMembers(AST);
    auto *ID = AST.getPreprocessor().getIdentifierInfo(T[-2].text(SM));
    const CXXRecordDecl *Pointee = nullptr;
    for (auto *D : AST.VisibleMembers->lookup(ID)) {
      auto *F = dyn_cast<FieldDecl>(D);
      if (!F || !SM.isWrittenInMainFile(F->getLocation()))
        continue;
      if (!F->getType()->isPointerType() || F->getType()->isDependentType())
        return {};
      auto *RD = F->getType()->getPointeeType()->getAsCXXRecordDecl();
      if (!RD || !RD->hasDefinition() ||
          (Pointee && Pointee != RD->getDefinition()))
        return {};
      Pointee = RD->getDefinition();
    }
    if (Pointee) {
      auto Matches =
          Pointee->lookup(AST.getPreprocessor().getIdentifierInfo(W.Text));
      if (Matches.isSingleResult() && isa<CXXMethodDecl>(*Matches.begin()))
        return navigationCandidates(AST, {*Matches.begin()});
    }
  }
  if (T[-1].kind() == tok::l_paren &&
      (T[-2].text(SM).ends_with("_DEPRECATE") ||
       T[-2].text(SM).ends_with("_DEPRECATE_MEMORY")) &&
      systemHeader(AST) && isDiscardedArgument(W, AST)) {
    if (auto API = localCRTFunction(AST, W.Text))
      return {std::move(*API)};
    auto Api = Lib.CFunctions.find(W.Text);
    if (Api != Lib.CFunctions.end())
      return {Api->second};
  }
  bool ErasedRank = W.Text == "rank_dynamic" &&
                    T[-1].kind() == tok::coloncolon &&
                    T[-2].text(SM) == "_Extents" &&
                    isDiscardedArgument(W, AST);
  if (!W.ExpandedToken && !ErasedRank &&
      !((W.Text == "_Unchecked_begin" || W.Text == "_Unchecked_end") &&
        T[-1].kind() == tok::period && T[-2].kind() == tok::r_paren &&
        isDiscardedArgument(W, AST)))
    return {};
  auto Found = Lib.Models.find(W.Text);
  if (Found == Lib.Models.end())
    return {};

  bool VerifyRange = W.Text == "_Verify_range" && T + 1 < Tokens.end() &&
                     T[1].kind() == tok::l_paren;
  if (!VerifyRange && T[-1].kind() != tok::coloncolon &&
      T[-1].kind() != tok::period && T[-1].kind() != tok::arrow)
    return {};
  auto &FM = SM.getFileManager();
  auto Dir =
      FM.getOptionalDirectoryRef(llvm::sys::path::parent_path(AST.tuPath()));
  if (!Dir || !llvm::any_of(Lib.Roots, [&](const std::string &Root) {
        return FM.getOptionalDirectoryRef(Root) == Dir;
      }))
    return {};
  unsigned Begin = SM.getFileOffset(T->location());
  auto Tree = SelectionTree::createRight(AST.getASTContext(), AST.getTokens(),
                                         Begin, Begin + T->length());
  auto *N = Tree.commonAncestor();
  if (!N && W.ExpandedToken)
    return {};
  if (N && (N->ASTNode.get<MemberExpr>() || N->ASTNode.get<DeclRefExpr>()) &&
      !(T[-1].kind() == tok::period && T[-2].text(SM) == "_Underlying"))
    return {};
  if (auto *TL = N ? N->ASTNode.get<TypeLoc>() : nullptr)
    if (!TL->getType()->isDependentType())
      return {};
  bool Qualified = T[-1].kind() == tok::coloncolon;
  auto *Q = Qualified ? qualifierToken(Tokens.begin(), T - 2) : T - 2;
  StringRef Base = Q->text(SM), Name = W.Text;
  StringRef Context;
  const CXXRecordDecl *Enclosing = nullptr;
  std::optional<unsigned> Arity;
  bool Requires = false;
  bool HasElement = false, BitIterator = false, ReconstructSpan = false;
  for (auto *P = N; P; P = P->Parent) {
    Requires |= P->ASTNode.get<RequiresExpr>() != nullptr;
    if (!Enclosing)
      if (auto *FD = P->ASTNode.get<FunctionDecl>())
        Enclosing = dyn_cast<CXXRecordDecl>(FD->getLexicalDeclContext());
    if (auto *Call = P->ASTNode.get<CallExpr>();
        Call && Call->getCallee()->IgnoreParenImpCasts() == N->ASTNode.get<Expr>() &&
        !llvm::any_of(Call->arguments(), [](const Expr *E) {
          return isa<PackExpansionExpr>(E);
        }))
      Arity = Call->getNumArgs();
    if (auto *If = P->ASTNode.get<IfStmt>(); If && If->isConstexpr()) {
      if (Name == "extent")
        for (const auto &Tok :
             AST.getTokens().expandedTokens(If->getCond()->getSourceRange()))
          ReconstructSpan |= Tok.text(SM) == "_Reconstruct_span";
      if (auto *U = dyn_cast<UnresolvedLookupExpr>(
              If->getCond()->IgnoreParenImpCasts()))
        BitIterator |=
            U->getName().getAsIdentifierInfo() ==
            AST.getPreprocessor().getIdentifierInfo("_Is_vb_iterator");
    }
    if (auto *RD = P->ASTNode.get<ClassTemplatePartialSpecializationDecl>())
      if (auto *Constraint = RD->getTemplateParameters()->getRequiresClause())
        for (auto Tok :
             AST.getTokens().expandedTokens(Constraint->getSourceRange()))
          HasElement |= Tok.text(SM) == "_Has_member_element_type";
    if (Context.empty())
      if (auto *D = P->ASTNode.get<NamedDecl>();
          D && D->getIdentifier() &&
          isa<ConceptDecl, CXXRecordDecl, FunctionDecl, TypeAliasDecl>(D))
        Context = D->getName();
  }
  auto Is = [](StringRef S, std::initializer_list<StringRef> Words) {
    return llvm::is_contained(Words, S);
  };
  auto *Member = N ? N->ASTNode.get<CXXDependentScopeMemberExpr>() : nullptr;
  // A written object template is stronger than a model's unqualified
  // owner name. In particular, the layout policies have distinct nested
  // mapping templates even when the extents argument is dependent.
  if (Member && !Member->isImplicitAccess() && Name == "extents" &&
      Arity == 0 && Member->getMemberLoc() == W.Location) {
    if (auto *CT = objectTemplate(Member->getBase()->getType()))
      if (auto *RD = CT->getTemplatedDecl()->getDefinition()) {
        auto Methods = RD->lookup(Member->getMember());
        if (Methods.isSingleResult())
          if (auto *M = dyn_cast<CXXMethodDecl>(*Methods.begin());
              M && !M->getNumParams() && M->isConst() && !M->isDeleted())
            return navigationCandidates(AST, {M});
      }
  }
  // A dependent ctype<CharT> can use the primary or a character-specific
  // specialization. Only extend lookup if Clang found the primary itself.
  bool CharacterFacet = false;
  if (N && Arity && Is(Name, {"is", "narrow", "widen", "tolower"}))
    for (auto [D, Relations] :
         allTargetDecls(N->ASTNode, AST.getHeuristicResolver()))
      if (auto *MD = dyn_cast<CXXMethodDecl>(D)) {
        auto *RD = MD->getParent();
        CharacterFacet |= RD->getDescribedClassTemplate() &&
                          RD->isInStdNamespace() && RD->getIdentifier() &&
                          RD->getName() == "ctype";
      }
  std::optional<unsigned> StorageBytes;
  if (Member && Arity && !Member->isImplicitAccess() && !Qualified &&
      Is(Name, {"load", "store", "exchange", "compare_exchange_strong",
                "wait", "notify_one", "notify_all"})) {
    if (!AST.VisibleMembers)
      collectVisibleMembers(AST);
    StorageBytes = atomicWidth(AST, Member->getBase());
  }
  bool StorageDispatch = false;
  if (Member && !Member->isImplicitAccess() && Member->isArrow() &&
      !Qualified && Arity &&
      Is(Name, {"load", "store", "exchange", "compare_exchange_strong"})) {
    auto Ty = Member->getBase()->getType();
    auto Object = Ty->isPointerType() ? Ty->getPointeeType() : QualType();
    auto *CT = Object.isNull() ? nullptr : objectTemplate(Object);
    if (CT && CT->isInStdNamespace() && CT->getIdentifier() &&
        CT->getName() == "atomic") {
      if (!Object.isVolatileQualified())
        StorageDispatch = true;
      else if (auto *Def = CT->getTemplatedDecl()->getDefinition()) {
        SmallVector<const NamedDecl *, 2> Matches;
        for (auto *D : Def->lookup(Member->getMember()))
          if (auto *F = dyn_cast<CXXMethodDecl>(D);
              F && F->isVolatile() && !F->isDeleted() &&
              F->getNumParams() == *Arity)
            Matches.push_back(F);
        if (Matches.size() == 1)
          return navigationCandidates(AST, Matches);
      }
    }
  }
  unsigned Insertion = 0;
  SeekArgument Seek = SeekArgument::Unknown;
  bool Moved = false;
  if (Member && !Member->isImplicitAccess() &&
      Member->getMemberLoc() == W.Location) {
    if (Name == "_Unwrapped") {
      if (auto Exact = functionArrayMember(AST, *Member); !Exact.empty())
        return Exact;
      Moved = movedObject(Member->getBase()) != nullptr;
    }
    if (Name == "_Seek_to" && N->Parent)
      if (auto *Call = N->Parent->ASTNode.get<CallExpr>())
        Seek = seekArgument(AST, *Call);
    // For c.insert(c.end(), x), c must support insertion and is mutable.
    // Do not infer this from an unrelated call such as out.insert(c.end(), x).
    if (Name == "end") {
      auto *Obj =
          dyn_cast<DeclRefExpr>(Member->getBase()->IgnoreParenImpCasts());
      auto *Inner = N->Parent ? N->Parent->ASTNode.get<CallExpr>() : nullptr;
      auto *Outer = Inner && N->Parent->Parent
                        ? N->Parent->Parent->ASTNode.get<CallExpr>()
                        : nullptr;
      if (Obj && !Obj->getType().isConstQualified() && Outer &&
          Outer->getNumArgs() == 2 &&
          Outer->getArg(0)->IgnoreParenImpCasts() == Inner) {
        auto *Op = dyn_cast<CXXDependentScopeMemberExpr>(
            Outer->getCallee()->IgnoreParenImpCasts());
        auto *Other =
            Op && !Op->isImplicitAccess()
                ? dyn_cast<DeclRefExpr>(Op->getBase()->IgnoreParenImpCasts())
                : nullptr;
        if (Other && Other->getDecl() == Obj->getDecl())
          Insertion =
              llvm::StringSwitch<unsigned>(Op->getMember().getAsString())
                  .Case("emplace", Model::Emplace)
                  .Case("insert", Model::Insert)
                  .Default(0);
      }
    }
  }
  // In a dependent class Clang can represent the field access itself as
  // dependent. Use the written field declaration before considering methods
  // with the same name on the containing formatter.
  StringRef Formatter;
  if (Base == "_Underlying" && (Name == "parse" || Name == "format")) {
    if (!AST.VisibleMembers)
      collectVisibleMembers(AST);
    auto *ID = AST.getPreprocessor().getIdentifierInfo(Base);
    for (auto *D : AST.VisibleMembers->lookup(ID)) {
      auto *Field = dyn_cast<FieldDecl>(D);
      if (!Field || !SM.isWrittenInMainFile(Field->getLocation()))
        continue;
      auto *RD = Field->getParent();
      if (!SM.isPointWithin(W.Location, SM.getExpansionLoc(RD->getBeginLoc()),
                            SM.getExpansionLoc(RD->getEndLoc())))
        continue;
      auto *Spec = Field->getType()->getAs<TemplateSpecializationType>();
      if (!Spec || Spec->template_arguments().empty())
        continue;
      auto *Template = Spec->getTemplateName().getAsTemplateDecl();
      const auto &Arg = Spec->template_arguments().front();
      if (!Template || !Template->getIdentifier() ||
          Template->getName() != "formatter" ||
          Arg.getKind() != TemplateArgument::Type)
        continue;
      if (Arg.getAsType()->isBooleanType())
        Formatter = "_Formatter_base";
      else if (auto *View =
                   Arg.getAsType()->getAs<TemplateSpecializationType>()) {
        auto *V = View->getTemplateName().getAsTemplateDecl();
        if (V && V->getIdentifier() && V->getName() == "_RefView")
          Formatter = "_Range_default_formatter";
        else if (V && V->getIdentifier() && V->getName() == "basic_string_view")
          Formatter = "_Formatter_base";
      }
    }
  }
  // numeric_limits<_Ty> inside a constrained standard template should offer
  // only specializations whose argument can satisfy those constraints. Read
  // the written static_assert conditions from the enclosing templated
  // declarations; they use the public type traits or the STL's _Is_any_of_v.
  unsigned NumericRequired = 0;
  if (Base == "numeric_limits" && T - Q == 5 &&
      Is(Q[2].text(SM), {"_Ty", "_Real"})) {
    StringRef TargetParam = Q[2].text(SM);
    llvm::SmallVector<const StaticAssertDecl *, 8> Asserts;
    llvm::SmallPtrSet<const StaticAssertDecl *, 16> SeenAsserts;
    auto AddAssert = [&](const StaticAssertDecl *SA) {
      if (SA && SeenAsserts.insert(SA).second)
        Asserts.push_back(SA);
    };
    auto AddBodyAsserts = [&](const Stmt *Body) {
      if (auto *CS = dyn_cast_or_null<CompoundStmt>(Body))
        for (const Stmt *Child : CS->body())
          if (auto *DS = dyn_cast<DeclStmt>(Child))
            for (auto *D : DS->decls())
              if (auto *SA = dyn_cast<StaticAssertDecl>(D))
                AddAssert(SA);
    };
    for (auto *P = N; P; P = P->Parent) {
      if (auto *RD = P->ASTNode.get<CXXRecordDecl>())
        for (auto *D : RD->decls())
          if (auto *SA = dyn_cast<StaticAssertDecl>(D))
            AddAssert(SA);
      if (auto *FD = P->ASTNode.get<FunctionDecl>();
          FD && FD->doesThisDeclarationHaveABody())
        AddBodyAsserts(FD->getBody());
    }
    // Default arguments and class-scope assertions can be outside the
    // selection node's ancestor chain. Find templated declarations whose
    // written source range contains the reference.
    if (Asserts.empty()) {
      auto ContainsQuery = [&](const Decl *D) {
        if (!D)
          return false;
        SourceLocation Begin = SM.getExpansionLoc(D->getBeginLoc());
        SourceLocation End = SM.getExpansionLoc(D->getEndLoc());
        return Begin.isValid() && End.isValid() &&
               SM.isPointWithin(W.Location, Begin, End);
      };
      auto Visit = [&](auto &&Self, const Decl *D) -> void {
        if (!D)
          return;
        if (auto *CT = dyn_cast<ClassTemplateDecl>(D)) {
          auto *RD = CT->getTemplatedDecl();
          if (RD && RD->isThisDeclarationADefinition() && ContainsQuery(RD))
            for (auto *Child : RD->decls())
              if (auto *SA = dyn_cast<StaticAssertDecl>(Child))
                AddAssert(SA);
          return;
        }
        if (auto *FT = dyn_cast<FunctionTemplateDecl>(D)) {
          auto *FD = FT->getTemplatedDecl();
          if (FD && FD->doesThisDeclarationHaveABody() && ContainsQuery(FD))
            AddBodyAsserts(FD->getBody());
          return;
        }
        if (auto *DC = dyn_cast<DeclContext>(D))
          for (auto *Child : DC->decls())
            Self(Self, Child);
      };
      Visit(Visit, AST.getASTContext().getTranslationUnitDecl());
    }
    auto TargetParm = [&](const Expr *E) -> const TemplateTypeParmDecl * {
      auto *U = dyn_cast_or_null<UnresolvedLookupExpr>(
          E ? E->IgnoreParenImpCasts() : nullptr);
      if (!U || U->template_arguments().empty())
        return nullptr;
      const auto &A = U->template_arguments().front().getArgument();
      if (A.getKind() != TemplateArgument::Type)
        return nullptr;
      auto *PT = A.getAsType()->getAs<TemplateTypeParmType>();
      if (!PT || !PT->getDecl() || PT->getDecl()->getName() != TargetParam)
        return nullptr;
      return PT->getDecl();
    };
    auto CategoryBits = [](unsigned F) {
      return F & (Model::Integral | Model::UnsignedInteger |
                  Model::StandardInteger | Model::StandardUnsignedInteger |
                  Model::Floating);
    };
    for (auto *SA : Asserts) {
      const Expr *Cond = SA->getAssertExpr();
      if (!Cond)
        continue;
      auto *U = dyn_cast<UnresolvedLookupExpr>(Cond->IgnoreParenImpCasts());
      if (U && U->getName().getAsString() == "_Is_any_of_v") {
        if (!TargetParm(Cond))
          continue;
        unsigned Common = ~0u;
        unsigned Count = 0;
        for (const auto &TL : U->template_arguments().drop_front()) {
          const auto &A = TL.getArgument();
          if (A.getKind() != TemplateArgument::Type)
            continue;
          unsigned F = numericClassFeatures(A.getAsType());
          if (!(F & Model::Arithmetic))
            continue;
          Common &= CategoryBits(F);
          ++Count;
        }
        if (Count)
          NumericRequired |= Common;
        continue;
      }
      // Only a conjunction of recognized type-trait calls on the template
      // parameter is a type constraint. Value assertions (for example the
      // engine's numeric_limits<_Ty>::digits lower bound) are not constraints
      // on which specialization exists, so ignore them.
      unsigned LocalRequired = 0;
      bool Unsupported = false, TouchesTarget = false;
      auto Visit = [&](auto &&Self, const Expr *E) -> void {
        if (!E || Unsupported)
          return;
        E = E->IgnoreParenImpCasts();
        if (auto *BO = dyn_cast<BinaryOperator>(E);
            BO && BO->getOpcode() == BO_LAnd) {
          Self(Self, BO->getLHS());
          Self(Self, BO->getRHS());
          return;
        }
        auto *Trait = dyn_cast<UnresolvedLookupExpr>(E);
        if (!Trait) {
          Unsupported = true;
          return;
        }
        if (!TargetParm(E))
          return;
        TouchesTarget = true;
        StringRef Name = Trait->getName().getAsString();
        if (Name == "is_integral_v")
          LocalRequired |= Model::Integral;
        else if (Name == "is_unsigned_v")
          LocalRequired |= Model::UnsignedInteger;
        else if (Name == "is_floating_point_v")
          LocalRequired |= Model::Floating;
        else
          Unsupported = true;
      };
      Visit(Visit, Cond);
      if (!Unsupported && TouchesTarget)
        NumericRequired |= LocalRequired;
    }
  }
  // unique_lock<_Mutex> forwards the locking protocol to its template
  // parameter. The standard mutex wrappers all satisfy that protocol; keep
  // every matching model, including the shared mutexes.
  bool UniqueLockContext = false;
  for (auto *P = N; P; P = P->Parent)
    if (auto *RD = P->ASTNode.get<CXXRecordDecl>())
      if (RD->isInStdNamespace() && RD->getIdentifier() &&
          RD->getName() == "unique_lock")
        UniqueLockContext = true;
  // _Default_allocator_traits is the specialization used for std::allocator.
  // Its dependent allocator calls cannot bind to the other allocator models.
  bool DefaultAllocatorTraits = false;
  for (auto *P = N; P; P = P->Parent)
    if (auto *RD = P->ASTNode.get<CXXRecordDecl>())
      if (RD->getIdentifier() && RD->isInStdNamespace() &&
          RD->getName() == "_Default_allocator_traits")
        DefaultAllocatorTraits = true;
  auto Match = [&](const Model &M) {
    StringRef Owner = M.Owner;
    auto Has = [&](unsigned Mask) { return (M.Features & Mask) != 0; };
    if (Arity && (*Arity < M.MinArgs || *Arity > M.MaxArgs))
      return false;
    if (Has(Model::BitVector) && flatBackingSequence(AST, T))
      return false;
    if (CharacterFacet)
      return Owner == "ctype" && M.Const;
    if (StorageDispatch && !StorageBytes)
      return Owner == "_Atomic_storage" && !Has(Model::ReferenceStorage);
    if (StorageBytes)
      return Owner == "_Atomic_storage" && !Has(Model::ReferenceStorage) &&
             (*StorageBytes == 0 || *StorageBytes == M.StorageBytes);
    // A forwarding method calls a member on the wrapped iterator. Its own
    // overload set is not evidence about that receiver.
    if (Enclosing && Enclosing->getIdentifier() && Owner == Enclosing->getName() &&
        Is(Name, {"_Unwrapped", "_Seek_to", "_Verify_offset", "_Verify_range"}))
      return false;
    if (Qualified && Name == "difference_type" && Base == "incrementable_traits")
      return Owner == Base;
    if (VerifyRange)
      return N->ASTNode.get<UnresolvedLookupExpr>() && Has(Model::Iterator) &&
             !(M.SentinelEnd && Enclosing && Enclosing->getIdentifier() &&
               Enclosing->getName() == "reverse_iterator");
    if (Base == "this" && Enclosing && Enclosing->getIdentifier() &&
        Enclosing->getName() == "atomic" && Enclosing->isInStdNamespace() &&
        Is(Name, {"load", "store", "exchange", "compare_exchange_strong"}))
      for (auto *P = N; P; P = P->Parent)
        if (auto *FD = P->ASTNode.get<FunctionDecl>()) {
          auto *MD = dyn_cast<CXXMethodDecl>(FD);
          if (MD && !MD->isVolatile())
            return Owner == "_Atomic_storage" && !Has(Model::ReferenceStorage);
          break;
        }
    if (Qualified) {
      if ((Name == "_Construct_from" || Name == "_Assign_from") &&
          Base == "_Mybase" && Enclosing && Enclosing->getIdentifier() &&
          Enclosing->getName().starts_with("_Non_trivial_"))
        return Is(Owner, {"_Optional_construct_base", "_Variant_base"});
      if ((Name == "rep" || Name == "period") &&
          (Base == "_Duration" ||
           (Is(Base, {"_Ty", "_DurationType", "_Precision"}) &&
            llvm::sys::path::filename(AST.tuPath()) == "chrono")))
        return Owner == "duration";
      if (Base == "_Uty" && Name == "error_type" &&
          llvm::sys::path::filename(AST.tuPath()) == "expected")
        return Owner == "expected";
      if (Base == "_Base" && Enclosing && Enclosing->getIdentifier() &&
          Enclosing->getName() == "atomic" && Enclosing->isInStdNamespace() &&
          Is(Name, {"load", "store", "exchange", "compare_exchange_strong",
                    "wait", "notify_one",
                    "notify_all"}))
        return Owner == "_Atomic_storage" && !Has(Model::ReferenceStorage);
      if (Base == "_Base" && Enclosing && Enclosing->getIdentifier() &&
          Enclosing->getName() == "atomic_ref" &&
          Is(Name, {"load", "store", "exchange", "compare_exchange_strong",
                    "notify_one", "notify_all"}))
        return Owner == "_Atomic_storage";
      if (Base == "numeric_limits" && T - Q == 5 &&
          Is(Q[2].text(SM), {"_Ty", "_Real"}) &&
          Is(Name, {"digits", "epsilon", "min", "max"})) {
        bool FloatOnly = Q[2].text(SM) == "_Real" ||
                         llvm::sys::path::filename(AST.tuPath()) == "complex";
        return Owner == "numeric_limits" &&
               Has(FloatOnly ? Model::Floating : Model::Arithmetic) &&
               (!NumericRequired ||
                (M.Features & NumericRequired) == NumericRequired);
      }
      if (Base == "allocator_traits" &&
          (Name.starts_with("propagate_on_container_") ||
           Name == "is_always_equal"))
        return Owner.ends_with("_allocator_traits");
      if (Base == "_Handler" && Name.starts_with("_On_") && Enclosing &&
          Enclosing->getNumBases() != 0)
        return Owner == "_Specs_setter" || Owner == "_Specs_handler" ||
               Owner == "_Dynamic_specs_handler";
      if (Base == "_Ctype" && Name == "space")
        return Owner == "_Ctype_constants_base";
      if (Base == "_Iter" && Name == "_Unwrap_when_unverified")
        return Owner.starts_with("_Iterator_base");
      if (Base == "_Mydeque" && Name == "_Block_size")
        return Owner == "_Deque_val";
      if (Base == "_Mybase" && Name == "format" && Enclosing &&
          Enclosing->getIdentifier() && Enclosing->getName() == "formatter")
        return Owner == "_Fill_tm_formatter";
      if (Base == "_Duration" && (Name == "min" || Name == "max"))
        return Owner == "duration" && M.Static;
      if (Base == "_StreamTy" && (Name == "char_type" || Name == "traits_type"))
        return Owner == "basic_ios";
      if (Is(Name, {"rank", "rank_dynamic"}) &&
          Is(Base, {"_Extents", "extents_type", "_OtherExtents"}))
        return Owner == "extents" && M.Static;
      if (Name == "extent" && ReconstructSpan && Base == "_Ty")
        return Owner == "span" && M.Static;
      if (Name == "iterator" && Is(Base, {"_Context", "_FormatContext"}))
        return Owner == "basic_format_context";
      if (Is(Name, {"index_type", "size_type"}) && Base == "_Extents")
        return Owner == "extents";
      if (Name == "data_handle_type" && Base == "_OtherAccessor")
        return Owner == "default_accessor";
      if (Name.starts_with("is_always_") && Base == "mapping_type")
        return Owner == "mapping" && M.Static;
      if (Base == "_Container" && Name == "size_type")
        return Has(Model::Container) &&
               Is(Owner, {"vector", "basic_string", "deque"});
      if (Base == "key_container_type" && Name == "difference_type")
        return Has(Model::Container) && Is(Owner, {"vector", "deque"});
      if (Name == "construct" &&
          (Base == "allocator_traits" || Base == "_Scoped_outermost_traits"))
        return Owner.ends_with("_allocator_traits") && M.Static;
      if (Is(Name, {"_Allocate", "_Allocate_aligned"}) && Base == "_Traits")
        return Is(Owner, {"_Default_allocate_traits",
                          "_Parallelism_allocate_traits"});
      if (Is(Name,
             {"goodbit", "eofbit", "badbit", "failbit", "adjustfield", "left"}))
        return Owner == "_Iosb" && (Base.contains("str") || Base == "_Myis" ||
                                    Base == "_Myos" || Base.contains("Ios"));
      if (Name == "ok")
        return Base.contains("Codecvt") && Owner == "codecvt_base";
      if (Name == "value" &&
          Is(Base, {"_Variant_init_index", "_Takes_task", "_IsTaskBased"}))
        return Owner == "integral_constant";
      if (Name == "_Threadpool_callback")
        return M.Static && Base == "_Work";
      if (Name == "id" || Name == "_Getcat")
        return Base.contains("Facet") && Has(Model::Facet) && M.Static;
      if (Name == "size" && M.Static &&
          Is(Base, {"_Ty", "_Pat", "remove_reference_t"}))
        return Is(Owner, {"empty_view", "single_view"});
      if (Name == "to_address")
        return Base == "pointer_traits" && Owner == "pointer_traits";
      if (Name == "type")
        return Base == "_RefWrap" && Owner == "reference_wrapper";
      if (Name == "size_type")
        return Base == "allocator_traits" &&
               Owner.ends_with("_allocator_traits");
      if ((Name == "_Multi" || Name == "_Kfn") && Base == "_Traits") {
        auto File = llvm::sys::path::filename(AST.tuPath());
        if (File == "xhash")
          return Is(Owner, {"_Umap_traits", "_Uset_traits"});
        if (File == "xtree")
          return Is(Owner, {"_Tmap_traits", "_Tset_traits"});
      }
      if (Name == "_Extract" || Name == "_Extractable")
        return Base == "_In_place_key_extractor" &&
               Owner.starts_with("_In_place_key_extract_") &&
               Owner.ends_with("_impl");
      if (Is(Name, {"min", "max", "result_type"}))
        return Has(Model::StaticBounds) &&
               (Context != "_Enable_if_seed_seq_t" || Base != "_Self" ||
                Has(Model::Seedable)) &&
               (Name == "result_type" || M.Static) &&
               (Is(Base, {"_Gen", "_Urng", "_Engine", "_Self"}) ||
                Context == "uniform_random_bit_generator" ||
                (Requires && Base == "_Ty"));
      if (Name == "is_transparent")
        return Requires && (Owner == "less" || Owner == "equal_to" ||
                            Owner == "greater" || Owner == "compare_three_way");
      if (Name == "allocator_type")
        return Base == "_Ty" && Has(Model::Container);
      if (Name == "mapped_type" || Name == "key_type")
        return Base == "_Rng" && Has(Model::Map) && Owner.contains("map");
      if ((Name == "element_type" || Name == "value_type") && Base == "_Ty" &&
          HasElement)
        return Owner == "span";
      if (Name == "element_type")
        return Base == "_Ty" &&
               (Has(Model::SmartPointer) ||
                (Has(Model::Container) && Has(Model::UncheckedRange)));
      if (Name == "difference_type" && Base == "_OutIt" && BitIterator)
        return Owner == "_Vb_iterator";
      if (Is(Name, {"iterator_concept", "iterator_category", "difference_type",
                    "pointer", "reference"}))
        return (Base == "_OutIt" || (Base == "_Ty" && Requires)) &&
               Has(Model::Iterator) && Has(Model::Seekable) &&
               Owner.contains("iterator");
      if (Name == "value_type") {
        if (Context == "_Flat_map_base" && Has(Model::BitVector) &&
            Is(Base, {"key_container_type", "mapped_container_type"}))
          return false;
        if (Base == "_Stringoid")
          return Has(Model::String);
        if (Base.contains("Container") || Base.contains("container_type"))
          return Is(Owner, {"vector", "deque", "basic_string"});
        if (Base.starts_with("_Al") || Context == "_Allocator" ||
            Context == "_Allocator_for_container")
          return Has(Model::Allocator) &&
                 Is(Owner, {"allocator", "polymorphic_allocator"});
        if (Base == "_Ty" &&
            (Requires || Context == "indirectly_readable_traits"))
          return Has(Model::Iterator) && Has(Model::Seekable) &&
                 Owner.contains("iterator");
      }
      // basic_regex defaults to regex_traits, whose inherited static
      // length wraps char_traits::length. Navigate to the wrapper itself.
      if (Base == "_RxTraits" && Name == "length" && Enclosing &&
          Enclosing->getIdentifier() && Enclosing->getName() == "basic_regex")
        return Owner == "_Regex_traits" && M.Static;
      if (Base == "traits_type" && Name == "eof")
        return Has(Model::Traits) && M.Static;
      if (Has(Model::Traits) &&
          (Base.contains("Traits") || Base == "_Tr" || Base == "char_traits"))
        return Is(Name, {"eq_int_type", "eof", "to_char_type", "to_int_type",
                         "length", "copy", "assign", "eq"});
      return false;
    }

    if (!Formatter.empty())
      return Owner == Formatter && (Owner != "_Range_default_formatter" ||
                                    Has(Model::SequenceFormatter));
    if (Is(Name, {"_Unchecked_begin", "_Unchecked_end"}) &&
        (Base == "__t" || Base == "_Val" || Base == ")"))
      return Has(Model::UncheckedRange) && M.MinArgs == 0 && M.Ref != RQ_RValue;
    if (!Member || Member->isImplicitAccess() ||
        Member->getMemberLoc() != W.Location)
      return false;
    auto Type = Member->getBase()->getType().getNonReferenceType();
    if (!Type->isDependentType())
      return false;
    // Extents and layout mappings expose different parts of the mdspan
    // interface. A mapping's extents() itself yields an extents object.
    if (Name == "extent" &&
        llvm::sys::path::filename(AST.tuPath()) == "mdspan") {
      auto *CE = dyn_cast<CallExpr>(Member->getBase()->IgnoreParenImpCasts());
      auto *Getter = CE ? dyn_cast<CXXDependentScopeMemberExpr>(
                              CE->getCallee()->IgnoreParenImpCasts())
                        : nullptr;
      if (Base == "_Exts" ||
          (Getter && Getter->getMember().isIdentifier() &&
           Getter->getMember().getAsString() == "extents"))
        return Owner == "extents" && !M.Static;
    }
    if (Name == "extents" && Is(Base, {"_Mapping", "_Other", "_Right"}) &&
        llvm::sys::path::filename(AST.tuPath()) == "mdspan")
      return Owner == "mapping";
    if (Name == "reserve" && Base == "_Cont" && Arity == 1)
      return Has(Model::Reservable) && !M.Static;
    if (Name == "destroy" && Arity == 1 && (Base == "_Al" || Base == ")"))
      return Has(Model::Allocator) && !M.Static;
    if (Is(Name, {"load", "exchange", "compare_exchange_strong"})) {
      auto *Spec = Type->getAs<TemplateSpecializationType>();
      auto *TD = Spec ? Spec->getTemplateName().getAsTemplateDecl() : nullptr;
      if (TD && TD->getIdentifier() && TD->isInStdNamespace() &&
          TD->getName() == "atomic" && !Type.isVolatileQualified())
        return Owner == "_Atomic_storage" && !Has(Model::ReferenceStorage);
    }
    if (Name == "index" || Name == "_Storage") {
      auto Obj = Type;
      if (Member->isArrow() && Obj->isPointerType())
        Obj = Obj->getPointeeType();
      auto *Spec = Obj->getAs<TemplateSpecializationType>();
      auto *TD = Spec ? Spec->getTemplateName().getAsTemplateDecl() : nullptr;
      if (TD && TD->getIdentifier() && TD->isInStdNamespace() &&
          TD->getName() == "variant")
        return Owner == "_Variant_base" && M.Ref != RQ_RValue &&
               (Name == "index" || M.Const == Obj.isConstQualified());
    }
    if ((Name == "cbegin" || Name == "cend") &&
        (Base == "_Lhs" || Base == "_Rhs") &&
        StringRef(Type.getAsString()).contains("_Derived"))
      return Owner == "_Flat_map_base";
    if (Name == "clear" && (Base == "keys" || Base == "values"))
      return Is(Owner, {"vector", "deque"});
    if (Name == "base" && Base == ")" && Context == "_Seek_to")
      return Owner == "counted_iterator" && M.Ref == RQ_RValue;
    if (Name == "base" && T - Tokens.begin() >= 4 &&
        T[-2].kind() == tok::r_paren && T[-3].kind() == tok::l_paren &&
        Is(T[-4].text(SM), {"begin", "end"}) && Enclosing &&
        Enclosing->getIdentifier() && Enclosing->getName() == "_Reverse_fn")
      return Owner == "reverse_iterator";
    if (Name == "_Ref" && (Base == "_Sum" || Base == "_Local"))
      return Owner == "_Storage_for";
    if (Is(Name, {"_Unwrapped", "_Seek_to", "_Verify_offset"})) {
      if (Enclosing && Enclosing->getIdentifier() &&
          Enclosing->getName() == "reverse_iterator" &&
          Has(Model::BelowBidirectional))
        return false;
      if (Seek == SeekArgument::LValue && M.ArgumentRef == RQ_RValue)
        return false;
      if ((Seek == SeekArgument::RValue ||
           (Seek == SeekArgument::Unwrapped && Has(Model::ValueUnwrap))) &&
          Has(Model::RValueSeek) && M.ArgumentRef == RQ_LValue)
        return false;
      if (Moved && Has(Model::RValueUnwrap) && M.Ref == RQ_LValue)
        return false;
      if (!Has(Model::Iterator) || Owner == Context ||
          (Type.isConstQualified() && !M.Const))
        return false;
      if (M.Ref == RQ_RValue && Member->getBase()->isLValue())
        return false;
      if (M.Ref == RQ_LValue && !M.Const && !Member->getBase()->isLValue())
        return false;
      return !Owner.contains("sentinel");
    }
    if (Insertion)
      return Has(Insertion) && !(M.Const && Has(Model::MutableEnd));
    if (Requires && Base == "__t" && Is(Name, {"begin", "end", "size"}))
      return Has(Model::UncheckedRange | Model::FixedView) && M.MinArgs == 0 &&
             M.Ref != RQ_RValue;
    // For actual parameter uses, let libraryCallTargets follow the observed
    // argument types, including inherited methods, before considering examples.
    if (Requires && Is(Name, {"begin", "end", "size", "data"}) &&
        (Base == "__t" || Base == "_Cont"))
      return Has(Model::Container) &&
             Is(Owner, {"vector", "basic_string", "array", "basic_string_view",
                        "span"});
    if (Name == "seed" && Base == "_Eng" && Enclosing &&
        Enclosing->getIdentifier() &&
        Enclosing->getName() == "discard_block_engine" &&
        Has(Model::Engine))
      return Is(Owner, {"linear_congruential_engine",
                        "subtract_with_carry_engine",
                        "mersenne_twister_engine"});
    if (UniqueLockContext && Base == "_Pmtx" &&
        Is(Name, {"lock", "unlock", "try_lock", "try_lock_for",
                  "try_lock_until"})) {
      if (Name == "try_lock_for" || Name == "try_lock_until")
        return Is(Owner, {"timed_mutex", "recursive_timed_mutex",
                          "shared_timed_mutex"});
      return Is(Owner, {"mutex", "recursive_mutex", "timed_mutex",
                        "recursive_timed_mutex", "shared_mutex",
                        "shared_timed_mutex", "_Mutex_base"});
    }
    if (Is(Name, {"allocate", "deallocate"})) {
      if (DefaultAllocatorTraits)
        return Owner == "allocator" && Has(Model::Allocator);
      return (Base == "_Alloc" || Base == "_Al") && Has(Model::Allocator) &&
             (Is(Owner, {"allocator", "polymorphic_allocator",
                         "scoped_allocator_adaptor"}) ||
              (Owner == "_Crt_allocator" && Enclosing &&
               Enclosing->getIdentifier() && Enclosing->getName() == "_Flist_node"));
    }
    return false;
  };
  std::vector<LocatedSymbol> Targets;
  for (const auto &M : Found->second)
    if (Match(M) && !llvm::any_of(Targets, [&](const LocatedSymbol &S) {
          return S.PreferredDeclaration == M.Symbol.PreferredDeclaration;
        }))
      Targets.push_back(M.Symbol);
  // Keep the general AST lookup for an argument shape that only the adaptor
  // model covers, so concrete trait/allocator implementations are not lost.
  if (Is(Name, {"allocate", "deallocate"}) && !Targets.empty() &&
      llvm::all_of(Targets, [&](const LocatedSymbol &S) {
        return llvm::sys::path::filename(S.PreferredDeclaration.uri.file()) ==
               "scoped_allocator";
      }))
    return {};
  return Targets;
}

static std::vector<LocatedSymbol> libraryCallTargets(ParsedAST &AST,
                                                     const Expr *Base,
                                                     StringRef Name,
                                                     const CallExpr *Call) {

  if (!AST.Library || !Base || !Call)
    return {};
  const auto &Lib = *AST.Library;
  auto &FM = AST.getSourceManager().getFileManager();
  auto Dir =
      FM.getOptionalDirectoryRef(llvm::sys::path::parent_path(AST.tuPath()));
  if (!Dir || !llvm::any_of(Lib.Roots, [&](const std::string &Root) {
        return FM.getOptionalDirectoryRef(Root) == Dir;
      }))
    return {};
  std::set<SymbolID> Owners;
  if (auto *DN = Base->getType()->getAs<DependentNameType>()) {
    auto Qual = DN->getQualifier();
    if (Qual.getKind() != NestedNameSpecifier::Kind::Type ||
        !DN->getIdentifier())
      return {};
    auto *RD = AST.getHeuristicResolver()->resolveTypeToTagDecl(
        QualType(Qual.getAsType(), 0));
    if (!RD || !RD->isInStdNamespace() || RD->getDefinition())
      return {};
    std::set<SymbolID> Seen;
    auto Find = [&](auto &&Self, SymbolID ID) -> void {
      if (!ID || !Seen.insert(ID).second)
        return;
      auto Names = Lib.Aliases.find(ID);
      if (Names != Lib.Aliases.end()) {
        auto It = Names->second.find(DN->getIdentifier()->getName());
        if (It != Names->second.end()) {
          Owners.insert(It->second);
          auto Specs = Lib.ExplicitSpecializations.find(It->second);
          if (Specs != Lib.ExplicitSpecializations.end())
            Owners.insert(Specs->second.begin(), Specs->second.end());
          return;
        }
      }
      auto Bases = Lib.Bases.find(ID);
      if (Bases != Lib.Bases.end())
        for (auto Parent : Bases->second)
          Self(Self, Parent);
    };
    Find(Find, getSymbolID(RD));
  } else {
    auto *Ref = dyn_cast<DeclRefExpr>(Base->IgnoreParenImpCasts());
    auto *P = Ref ? dyn_cast<ParmVarDecl>(Ref->getDecl()) : nullptr;
    if (!P || !P->getType().getNonReferenceType()->isTemplateTypeParmType())
      return {};
    auto *FD = dyn_cast<FunctionDecl>(P->getDeclContext());
    if (!FD || !FD->isInStdNamespace())
      return {};
    auto Found =
        Lib.Arguments.find({getSymbolID(FD), P->getFunctionScopeIndex()});
    if (Found == Lib.Arguments.end())
      return {};
    Owners = Found->second;
  }
  // Deduplicate common bases before retrieving overloads, so map and
  // multimap sharing a tree implementation do not produce duplicate hits.
  std::set<SymbolID> Seen, Providers;
  auto Lookup = [&](auto &&Self, SymbolID Owner) -> void {
    if (!Owner || !Seen.insert(Owner).second)
      return;
    auto R = Lib.Members.find(Owner);
    if (R != Lib.Members.end() && R->second.count(Name)) {
      Providers.insert(Owner);
      return;
    }
    auto Bases = Lib.Bases.find(Owner);
    if (Bases != Lib.Bases.end())
      for (auto Parent : Bases->second)
        Self(Self, Parent);
  };
  for (auto Owner : Owners)
    Lookup(Lookup, Owner);
  std::vector<LocatedSymbol> Results;
  for (auto Owner : Providers) {
    auto R = Lib.Members.find(Owner);
    if (R == Lib.Members.end())
      continue;
    auto Methods = R->second.find(Name);
    if (Methods == R->second.end())
      continue;
    auto T = Base->getType();
    unsigned Best = 0;
    auto Start = Results.size();
    for (auto &M : Methods->second) {
      if (Call->getNumArgs() < M.Min || Call->getNumArgs() > M.Max ||
          (!M.Static && ((T.isConstQualified() && !M.Const) ||
                         (T.isVolatileQualified() && !M.Volatile))))
        continue;
      unsigned Rank = 1 + (T.isConstQualified() == M.Const) +
                      (T.isVolatileQualified() == M.Volatile);
      if (Rank > Best) {
        Results.resize(Start);
        Best = Rank;
      }
      if (Best == Rank)
        Results.push_back(M.Target);
    }
  }
  if (Results.size() > (Providers.size() <= 2 ? 12u : 5u))
    return {};
  return Results;
}

// The primary header may only forward-declare the receiver. In that case
// consult the same toolchain's stdlib index. Never use an ordinary project
// symbol, a free function, or a partial fuzzy search result as a member.
static std::vector<LocatedSymbol> indexedSDKMembers(ParsedAST &AST,
                                                    const SymbolIndex *Index,
                                                    StringRef Name, bool Call) {
  if (!Index)
    return {};
  FuzzyFindRequest Req;
  Req.Query = Name.str();
  Req.AnyScope = true;
  Req.Limit = 128;
  std::vector<LocatedSymbol> Results;
  auto &FM = AST.getSourceManager().getFileManager();
  auto Dir =
      FM.getOptionalDirectoryRef(llvm::sys::path::parent_path(AST.tuPath()));
  bool Partial = Index->fuzzyFind(Req, [&](const Symbol &Sym) {
    if (Sym.Name != Name || !Sym.Scope.starts_with("std::") ||
        (Sym.Origin & SymbolOrigin::StdLib) == SymbolOrigin::Unknown)
      return;
    using K = index::SymbolKind;
    auto Kind = Sym.SymInfo.Kind;
    if (Call ? Kind != K::InstanceMethod && Kind != K::StaticMethod
             : Kind != K::Field)
      return;
    auto Decl = indexToLSPLocation(Sym.CanonicalDeclaration, AST.tuPath());
    if (!Decl) {
      llvm::consumeError(Decl.takeError());
      return;
    }
    if (Dir && FM.getOptionalDirectoryRef(
                   llvm::sys::path::parent_path(Decl->uri.file())) == Dir)
      Results.push_back({Name.str(), *Decl, std::nullopt, Sym.ID});
  });
  if (Partial || Results.size() > 5)
    return {};
  return Results;
}

// An unresolved template parameter may have no defaults or instantiations.
// For a direct receiver, compare the other operations on that exact variable
// in this function. An unrelated class with only one common member should
// not win solely because its declaration is in the main file.
static llvm::SmallPtrSet<const IdentifierInfo *, 8>
receiverOperations(const SelectionTree::Node *N, const Expr *Base) {
  llvm::SmallPtrSet<const IdentifierInfo *, 8> Names;
  auto *Ref =
      Base ? dyn_cast<DeclRefExpr>(Base->IgnoreParenImpCasts()) : nullptr;
  if (!Ref || !Base->getType()->isDependentType())
    return Names;
  auto Scan = [&](auto &&Self, const Stmt *S) -> void {
    if (!S || Names.size() >= 16)
      return;
    if (auto *M = dyn_cast<CXXDependentScopeMemberExpr>(S);
        M && !M->isImplicitAccess()) {
      auto *Other = dyn_cast<DeclRefExpr>(M->getBase()->IgnoreParenImpCasts());
      if (Other && Other->getDecl() == Ref->getDecl())
        if (auto *ID = M->getMember().getAsIdentifierInfo())
          Names.insert(ID);
    }
    for (auto *Child : S->children())
      Self(Self, Child);
  };
  for (auto *P = N; P; P = P->Parent)
    if (auto *FD = P->ASTNode.get<FunctionDecl>()) {
      Scan(Scan, FD->getBody());
      break;
    }
  return Names;
}

// MSVC's atomic<T> dispatches to partial specializations parameterized
// by sizeof(T). Even if a chain of dependent member accesses has no type,
// the field declaration can specify a fixed-width payload.
// Zero denotes a known atomic field with a still-dependent payload.
static std::optional<unsigned> atomicWidth(ParsedAST &AST, const Expr *Base) {
  auto &Ctx = AST.getASTContext();
  // An already resolved field (MemberExpr) can have a dependent payload.
  // A dependent pointee doesn't make a default-address-space pointer wider.
  auto PayloadType = [&](QualType Object) -> QualType {
    auto *Spec = Object->getAs<TemplateSpecializationType>();
    if (!Spec || Spec->template_arguments().size() != 1)
      return {};
    auto *TD = Spec->getTemplateName().getAsTemplateDecl();
    const auto &Arg = Spec->template_arguments().front();
    if (!TD || !TD->isInStdNamespace() || !TD->getIdentifier() ||
        TD->getName() != "atomic" || Arg.getKind() != TemplateArgument::Type)
      return {};
    auto T = Arg.getAsType();
    if (T->isPointerType() &&
        T->getPointeeType().getAddressSpace() == LangAS::Default)
      return Ctx.VoidPtrTy;
    return T;
  };
  if (Base && !Base->getType().isVolatileQualified()) {
    QualType Payload = PayloadType(Base->getType());
    if (!Payload.isNull() && !Payload->isDependentType() &&
        !Payload->isIncompleteType() && Payload->isObjectType())
      return Ctx.getTypeSizeInChars(Payload).getQuantity();
  }
  auto *Member =
      Base ? dyn_cast<CXXDependentScopeMemberExpr>(Base->IgnoreParenImpCasts())
           : nullptr;
  if (!Member || !Member->getMember().isIdentifier())
    return std::nullopt;
  auto &SM = AST.getSourceManager();
  std::optional<unsigned> Width;
  const CXXRecordDecl *Owner = nullptr;
  if (!Member->isImplicitAccess()) {
    auto T = Member->getBaseType().getNonReferenceType();
    if (Member->isArrow() && T->isPointerType())
      T = T->getPointeeType();
    if (T.isVolatileQualified())
      return std::nullopt;
    if (auto *Ded = T->getAs<DeducedTemplateSpecializationType>()) {
      if (auto *CT = dyn_cast_or_null<ClassTemplateDecl>(
              Ded->getTemplateName().getAsTemplateDecl()))
        Owner = CT->getTemplatedDecl();
    } else {
      Owner = dyn_cast_or_null<CXXRecordDecl>(
          AST.getHeuristicResolver()->resolveTypeToTagDecl(T));
    }
  }
  for (auto *D :
       AST.VisibleMembers->lookup(Member->getMember().getAsIdentifierInfo())) {
    auto *F = dyn_cast<FieldDecl>(D);
    if (!F || !SM.isWrittenInMainFile(SM.getExpansionLoc(F->getLocation())))
      continue;
    if (Owner &&
        Owner->getCanonicalDecl() != F->getParent()->getCanonicalDecl())
      continue;
    if (F->getType().isVolatileQualified())
      return std::nullopt;
    auto T = PayloadType(F->getType());
    if (T.isNull())
      continue;
    if (auto *ET = T->getAs<EnumType>())
      if (ET->getDecl()->isFixed())
        T = ET->getDecl()->getIntegerType();
    if (!T.isNull() && T->isDependentType() && Owner)
      return 0;
    if (T.isNull() || T->isDependentType() || T->isIncompleteType())
      return std::nullopt;
    unsigned Bytes = Ctx.getTypeSizeInChars(T).getQuantity();
    if (Width && *Width != Bytes)
      return std::nullopt;
    Width = Bytes;
  }
  return Width;
}

// For an undeduced auto return, consider concrete return statements and
// the declared result of each overload called by a return statement.
// Do not enter local classes or lambdas with their own return types.
static void writtenResults(const FunctionDecl *F,
                           llvm::function_ref<void(QualType)> Remember) {
  if (!F->getReturnType()->getContainedAutoType()) {
    Remember(F->getReturnType());
    return;
  }
  auto Visit = [&](auto &&Self, const Stmt *S) -> void {
    if (!S)
      return;
    if (auto *Ret = dyn_cast<ReturnStmt>(S)) {
      auto *Val = Ret->getRetValue();
      if (!Val)
        return;
      Remember(Val->getType());
      if (auto *C = dyn_cast<CallExpr>(Val->IgnoreParenImpCasts())) {
        if (auto *FD = C->getDirectCallee())
          Remember(FD->getReturnType());
        else if (auto *O = dyn_cast<UnresolvedLookupExpr>(
                     C->getCallee()->IgnoreParenImpCasts()))
          for (auto *D : O->decls())
            if (auto *FD = dyn_cast<FunctionDecl>(D->getUnderlyingDecl()))
              Remember(FD->getReturnType());
      }
    } else if (isa<CompoundStmt, IfStmt, SwitchStmt, SwitchCase>(S))
      for (auto *Child : S->children())
        Self(Self, Child);
  };
  Visit(Visit, F->getBody());
}

// The global fuzzy search cannot distinguish a field from a method, and
// drops frequent names entirely. Prefer a small set of viable members
// reachable through the current header's real include graph.
static std::vector<LocatedSymbol>
visibleMemberCandidates(ParsedAST &AST, const SpelledWord &W, bool Discarded,
                        const SymbolIndex *Index) {
  auto &SM = AST.getSourceManager();
  auto Spelled = AST.getTokens().spelledTokens(SM.getMainFileID());
  auto *Tok = W.SpelledToken;
  if (!Tok || !W.LikelyIdentifier || Tok == Spelled.begin() ||
      Tok + 1 == Spelled.end() || !systemHeader(AST))
    return {};
  bool TemplateID =
      Tok - Spelled.begin() >= 2 && Tok[-1].kind() == tok::kw_template;
  auto Op = Tok[TemplateID ? -2 : -1].kind();
  bool Member = Op == tok::period || Op == tok::arrow || Op == tok::coloncolon;
  bool Call = Tok[1].kind() == tok::l_paren ||
              (Tok + 2 < Spelled.end() && Tok[1].kind() == tok::r_paren &&
               Tok[2].kind() == tok::l_paren);
  bool Designator =
      Op == tok::period && Tok[1].kind() == tok::equal &&
      Tok - Spelled.begin() >= 2 &&
      (Tok[-2].kind() == tok::l_brace || Tok[-2].kind() == tok::comma);
  unsigned Offset = SM.getFileOffset(W.Location);
  auto ST = SelectionTree::createRight(AST.getASTContext(), AST.getTokens(),
                                       Offset, Offset + Tok->length());
  auto *N = ST.commonAncestor();
  const Expr *Base = nullptr;
  const CallExpr *Invocation = nullptr;
  if (TemplateID && N && N->Parent && N->Parent->ASTNode.get<CallExpr>())
    Call = true;
  if (TemplateID && Op != tok::coloncolon)
    Call = true;
  if (Discarded && Op == tok::coloncolon && Tok - Spelled.begin() >= 2 &&
      Tok[-2].kind() == tok::identifier) {
    if (!AST.VisibleMembers)
      collectVisibleMembers(AST);
    auto *ID = AST.getPreprocessor().getIdentifierInfo(W.Text);
    SmallVector<const NamedDecl *, 2> Matches;
    for (auto *D : AST.VisibleMembers->lookup(ID)) {
      auto *Owner = dyn_cast<EnumDecl>(D->getDeclContext());
      if (!Owner)
        continue;
      auto *NS = dyn_cast<NamespaceDecl>(Owner->getDeclContext());
      if ((Owner->getIdentifier() && Owner->getName() == Tok[-2].text(SM)) ||
          (!Owner->isScoped() && NS && NS->getIdentifier() &&
           NS->getName() == Tok[-2].text(SM)))
        Matches.push_back(D);
    }
    if (!Matches.empty())
      return navigationCandidates(AST, Matches);
  }
  bool GlobalUsing = Op == tok::coloncolon && Tok - Spelled.begin() >= 2 &&
                     Tok[-2].kind() == tok::kw_using;
  // The identifier produced by token pasting has a different spelling.
  // Use the expanded name to find the declaration, then map it back to
  // the corresponding argument at the declaration's macro invocation.
  if (Discarded && Op == tok::l_paren && Tok[1].kind() == tok::r_paren) {
    for (auto E : AST.getTokens().expansionsOverlapping({Tok, 1})) {
      if (E.Expanded.size() != 1 ||
          E.Expanded.front().kind() != tok::identifier)
        continue;
      auto Expanded = E.Expanded.front().text(SM);
      if (Expanded == W.Text || !Expanded.starts_with(W.Text))
        continue;
      if (!AST.VisibleMembers)
        collectVisibleMembers(AST);
      auto *ID = AST.getPreprocessor().getIdentifierInfo(Expanded);
      for (auto *D : AST.VisibleMembers->lookup(ID)) {
        auto L = SM.getExpansionLoc(D->getLocation());
        if (!isa<FunctionDecl>(D) || !SM.isWrittenInMainFile(L) ||
            !SM.isBeforeInTranslationUnit(L, W.Location))
          continue;
        auto Def = syntax::spelledTokensTouching(L, AST.getTokens());
        for (auto &T : Def)
          if (T.location() == L && T.text(SM) == E.Spelled.front().text(SM))
            for (auto Ref : AST.getTokens().expansionsOverlapping({&T, 1}))
              for (auto &Arg : Ref.Spelled)
                if (Arg.text(SM) == W.Text)
                  if (auto Loc = makeLocation(AST.getASTContext(),
                                              Arg.location(), AST.tuPath()))
                    return {{W.Text.str(), *Loc, std::nullopt, getSymbolID(D)}};
      }
    }
  }
  if (!Member || GlobalUsing) {
    bool TypeUse = GlobalUsing || (N && N->ASTNode.get<TypeLoc>());
    if (N && N->ASTNode.get<LinkageSpecDecl>() && W.ExpandedToken &&
        (Tok[1].kind() == tok::comma || Tok[1].kind() == tok::r_paren))
      TypeUse = true;
    if (!TypeUse && W.ExpandedToken && Tok[1].kind() != tok::l_paren)
      TypeUse =
          Tok[1].kind() == tok::identifier || Tok[1].kind() == tok::amp ||
          Tok[1].kind() == tok::star || Tok[1].kind() == tok::ampamp ||
          ((Op == tok::l_paren || Op == tok::comma) &&
           (Tok[1].kind() == tok::r_paren || Tok[1].kind() == tok::comma));
    bool Unresolved = N && N->ASTNode.get<UnresolvedLookupExpr>();
    if (!Discarded && Tok[1].kind() != tok::less && !TypeUse && !Unresolved)
      return {};
    if (!AST.VisibleMembers)
      collectVisibleMembers(AST);
    SmallVector<const NamedDecl *, 4> Matches;
    auto *ID = AST.getPreprocessor().getIdentifierInfo(W.Text);
    auto It = AST.VisibleMembers->find(ID);
    if (It != AST.VisibleMembers->end())
      for (auto *D : It->second)
        if (auto *Scope = D->getDeclContext()->getRedeclContext()) {
          bool Local =
              SM.isWrittenInMainFile(SM.getExpansionLoc(D->getLocation()));
          // Sharing a header does not make an unrelated namespace visible
          // in a discarded macro argument. Check every reopened block.
          if (Discarded && !GlobalUsing && Local && !D->isInStdNamespace())
            if (auto *NS = dyn_cast<NamespaceDecl>(Scope))
              if (!NS->isAnonymousNamespace() && !NS->isInline() &&
                  llvm::none_of(NS->redecls(), [&](const NamespaceDecl *Block) {
                    return SM.isPointWithin(W.Location, Block->getBeginLoc(),
                                            Block->getEndLoc());
                  }))
                continue;
          if (Discarded && Local && isa<FunctionDecl>(D) &&
              Scope->isFileContext() &&
              (SM.isBeforeInTranslationUnit(D->getLocation(), W.Location) ||
               cast<FunctionDecl>(D)->isExternC())) {
            Matches.push_back(D);
            continue;
          }
          if (Unresolved && Call && Local && isa<FunctionDecl>(D) &&
              Scope->isFileContext()) {
            Matches.push_back(D);
            continue;
          }
          if (!SM.isBeforeInTranslationUnit(D->getLocation(), W.Location))
            continue;
          if (Discarded && !GlobalUsing &&
              ((Scope->isFileContext() &&
                (Scope->isTranslationUnit() || D->isInStdNamespace() ||
                 Local) &&
                isa<VarDecl, TypedefNameDecl, TagDecl>(D)) ||
               (Local && isa<EnumConstantDecl>(D) &&
                !cast<EnumDecl>(D->getDeclContext())->isScoped()))) {
            Matches.push_back(D);
            continue;
          }
          if (Scope->isFileContext() &&
              ((Discarded && isa<ConceptDecl>(D) &&
                Tok[1].kind() == tok::less) ||
               (D->isInStdNamespace() && D->getDescribedTemplate()) ||
               (TypeUse &&
                (Scope->isTranslationUnit() || D->isInStdNamespace()) &&
                isa<TypedefNameDecl, CXXRecordDecl>(D)) ||
               (Discarded &&
                ((Tok[1].kind() == tok::coloncolon && isa<EnumDecl>(D)) ||
                 (Call && isa<VarDecl, FunctionDecl>(D))))))
            Matches.push_back(D);
          if (auto *RD = dyn_cast<CXXRecordDecl>(Scope))
            if (Local && SM.isPointWithin(W.Location, RD->getBeginLoc(),
                                          RD->getEndLoc()))
              Matches.push_back(D);
        }
    if (Discarded && Matches.size() > 1) {
      auto Namespace = [&](const NamedDecl *D) {
        auto *DC = D->getDeclContext()->getRedeclContext();
        return isa<NamespaceDecl>(DC) ? cast<NamespaceDecl>(DC) : nullptr;
      };
      const NamespaceDecl *Nearest = nullptr;
      for (auto *D : Matches)
        if (auto *NS = Namespace(D))
          for (auto *Block : NS->redecls())
            if (SM.isPointWithin(W.Location, Block->getBeginLoc(),
                                 Block->getEndLoc()) &&
                (!Nearest || SM.isBeforeInTranslationUnit(
                                 Nearest->getBeginLoc(), Block->getBeginLoc())))
              Nearest = Block;
      if (Nearest)
        llvm::erase_if(Matches, [&](auto *D) {
          auto *NS = Namespace(D);
          return !NS || NS->getCanonicalDecl() != Nearest->getCanonicalDecl();
        });
    }
    if (TypeUse) {
      // A builtin typedef may also have an SDK spelling and one in Clang's
      // resource headers. Prefer a redeclaration in the SDK being browsed.
      auto &FM = SM.getFileManager();
      auto Dir = FM.getOptionalDirectoryRef(
          llvm::sys::path::parent_path(AST.tuPath()));
      for (auto *D : AST.getASTContext().getTranslationUnitDecl()->lookup(ID)) {
        if (!isa<TypedefNameDecl, CXXRecordDecl>(D) || D->isInvalidDecl())
          continue;
        for (auto *Decl : D->redecls()) {
          auto *R = dyn_cast<NamedDecl>(Decl);
          if (!R || R->isInvalidDecl() || R->isImplicit() ||
              !R->getLocation().isFileID() ||
              !SM.isBeforeInTranslationUnit(R->getLocation(), W.Location))
            continue;
          auto File = SM.getFileEntryRefForID(SM.getFileID(R->getLocation()));
          if (File && File->getDir() == Dir)
            return navigationCandidates(AST, {R});
          if (Matches.empty())
            Matches.push_back(R);
        }
      }
    }
    return navigationCandidates(AST, Matches);
  }
  if (N) {
    if (auto *M = N->ASTNode.get<CXXDependentScopeMemberExpr>()) {
      if (!M->isImplicitAccess())
        Base = M->getBase();
    } else if (auto *M = N->ASTNode.get<UnresolvedMemberExpr>()) {
      // A call through a dependent receiver is represented as an unresolved
      // overload set rather than a dependent-scope member expression. Keep
      // its written receiver so type evidence can select the right base.
      if (!M->isImplicitAccess())
        Base = M->getBase();
    } else if (!N->ASTNode.get<DependentScopeDeclRefExpr>() && !Designator &&
               !TemplateID && !Discarded &&
               !(Op == tok::coloncolon && N->ASTNode.get<TypeLoc>())) {
      return {};
    }
    if (Call && N->Parent) {
      auto *Parent = N->Parent;
      while (Parent && Parent->ASTNode.get<ParenExpr>())
        Parent = Parent->Parent;
      if (Parent)
        Invocation = Parent->ASTNode.get<CallExpr>();
    }
  } else if (!Discarded && !Designator) {
    return {};
  }
  // std::move preserves the object type. A declared && member on that
  // type is stronger evidence than unrelated same-name index entries.
  if (Base && Invocation && Op == tok::period)
    if (const Expr *Object = movedObject(Base))
      if (auto *RD = Object->getType()->getAsCXXRecordDecl();
          RD && RD->hasDefinition()) {
        auto Members = RD->getDefinition()->lookup(
            AST.getPreprocessor().getIdentifierInfo(W.Text));
        if (Members.isSingleResult())
          if (auto *M = dyn_cast<CXXMethodDecl>(*Members.begin());
              M && M->getRefQualifier() == RQ_RValue && !M->isDeleted() &&
              acceptsArguments(*M, *Invocation))
            return navigationCandidates(AST, {M});
      }
  if (auto Targets = libraryCallTargets(AST, Base, W.Text, Invocation);
      !Targets.empty())
    return Targets;
  if (!AST.VisibleMembers)
    collectVisibleMembers(AST);
  auto *ID = AST.getPreprocessor().getIdentifierInfo(W.Text);
  auto It = AST.VisibleMembers->find(ID);
  if (It == AST.VisibleMembers->end())
    return indexedSDKMembers(AST, Index, W.Text, Call);

  if (Designator && N) {
    for (auto *P = N->Parent; P; P = P->Parent) {
      QualType Type;
      if (auto *C = P->ASTNode.get<CXXUnresolvedConstructExpr>())
        Type = C->getTypeAsWritten();
      else if (auto *I = P->ASTNode.get<InitListExpr>())
        Type = I->getType();
      else if (auto *C = P->ASTNode.get<CXXFunctionalCastExpr>())
        Type = C->getTypeAsWritten();
      else
        break;
      if (!Type.isNull())
        if (auto *RD = dyn_cast_or_null<CXXRecordDecl>(
                AST.getHeuristicResolver()->resolveTypeToTagDecl(Type)))
          if (auto *Def = RD->getDefinition())
            for (auto *F : Def->fields())
              if (F->getIdentifier() == ID)
                return navigationCandidates(AST, {F});
    }
  }
  if (TemplateID && !Call && N && N->ASTNode.get<TypeLoc>() &&
      N->ASTNode.get<TypeLoc>()->getType()->isDependentType()) {
    SmallVector<const NamedDecl *> Nested;
    for (auto *D : It->second)
      if (auto *R = dyn_cast<CXXRecordDecl>(D))
        if (R->getDescribedClassTemplate() && R->getDeclContext()->isRecord() &&
            SM.isWrittenInMainFile(R->getLocation()))
          Nested.push_back(R->getCanonicalDecl());
    if (!Nested.empty())
      return navigationCandidates(AST, Nested);
  }
  // In a discarded range check, only a distribution with a floating
  // result type justifies restricting numeric_limits to real types.
  if (Discarded && Call && Op == tok::coloncolon &&
      Tok - Spelled.begin() >= 5 && Tok[-2].kind() == tok::greater &&
      Tok[-4].kind() == tok::less && Tok[-5].text(SM) == "numeric_limits" &&
      W.Text == "max" && llvm::sys::path::filename(AST.tuPath()) == "random") {
    bool Real = false;
    for (auto *D :
         AST.VisibleMembers->lookup(AST.getPreprocessor().getIdentifierInfo(
             "uniform_real_distribution")))
      Real |= isa<CXXRecordDecl>(D) && D->isInStdNamespace() &&
              SM.isPointWithin(W.Location, D->getBeginLoc(), D->getEndLoc());
    SmallVector<const NamedDecl *> Numeric;
    for (auto *D : It->second)
      if (auto *M = dyn_cast<CXXMethodDecl>(D))
        if (auto *Spec =
                dyn_cast<ClassTemplateSpecializationDecl>(M->getParent()))
          if (Spec->getIdentifier() && Spec->isInStdNamespace() &&
              Spec->getName() == "numeric_limits" &&
              Spec->getTemplateArgs().size() == 1 &&
              Spec->getTemplateArgs()[0].getKind() == TemplateArgument::Type &&
              Spec->getTemplateArgs()[0].getAsType()->isFloatingType())
            Numeric.push_back(M);
    if (Real && !Numeric.empty())
      return navigationCandidates(AST, Numeric);
  }

  auto &Includes = AST.getIncludeStructure();
  auto Depths = Includes.includeDepth();
  auto *Resolver = AST.getHeuristicResolver();
  llvm::SmallPtrSet<const CXXRecordDecl *, 8> Receivers;
  llvm::SmallPtrSet<const CXXRecordDecl *, 8> Related;
  llvm::SmallPtrSet<const Type *, 16> Visited;
  // Follow the written types of aliases, class-template arguments and
  // direct base specifiers as weaker evidence. Use no implicit instantiation.
  auto Relate = [&](auto &&Self, QualType T) -> void {
    if (T.isNull() || Visited.size() >= 32 ||
        !Visited.insert(T.getTypePtr()).second)
      return;
    T = T.getNonReferenceType();
    if (T->isPointerType())
      T = T->getPointeeType();
    if (auto *R = dyn_cast_or_null<CXXRecordDecl>(
            Resolver->resolveTypeToTagDecl(T))) {
      Related.insert(R->getCanonicalDecl());
      if (auto *Def = R->getDefinition())
        for (auto &B : Def->bases())
          Self(Self, B.getType());
      // An explicit specialization may provide its own storage base,
      // e.g. the scalar specializations of std::complex.
      if (T->isDependentType() && R->isInStdNamespace())
        if (auto *CT = R->getDescribedClassTemplate())
          for (auto *Spec : CT->specializations())
            if (Spec->getSpecializationKind() == TSK_ExplicitSpecialization &&
                Spec->isThisDeclarationADefinition())
              for (auto &B : Spec->bases())
                Self(Self, B.getType());
    }
    if (const auto *TD = T->getAs<TypedefType>())
      Self(Self, TD->getDecl()->getUnderlyingType());
    if (auto *DN = T->getAs<DependentNameType>()) {
      // Follow qualified aliases one declaration at a time, e.g.
      // Map::const_iterator -> Base::const_iterator -> List::const_iterator.
      auto Qual = DN->getQualifier();
      if (Qual.getKind() == NestedNameSpecifier::Kind::Type &&
          DN->getIdentifier()) {
        auto *R = dyn_cast_or_null<CXXRecordDecl>(
            Resolver->resolveTypeToTagDecl(QualType(Qual.getAsType(), 0)));
        if (R && R->getDefinition())
          for (auto *Decl : R->getDefinition()->lookup(DN->getIdentifier()))
            if (auto *Alias = dyn_cast<TypedefNameDecl>(Decl))
              Self(Self, Alias->getUnderlyingType());
      }
    }
    if (auto *TS = dyn_cast<TemplateSpecializationType>(T.getTypePtr())) {
      if (TS->isTypeAlias())
        Self(Self, TS->getAliasedType());
      for (auto &A : TS->template_arguments())
        if (A.getKind() == TemplateArgument::Type)
          Self(Self, A.getAsType());
    }
  };
  bool ConstObject =
      Base && Op == tok::period && Base->getType().isConstQualified();
  // For a dependent receiver, keep type evidence supplied by its written
  // template arguments and its initializer (e.g. use_facet<Facet<T>>(loc)).
  auto Remember = [&](QualType T) {
    if (T.isNull())
      return;
    T = T.getNonReferenceType();
    if (T->isPointerType())
      T = T->getPointeeType();
    if (auto *R =
            dyn_cast_or_null<CXXRecordDecl>(Resolver->resolveTypeToTagDecl(T)))
      if (Receivers.insert(R->getCanonicalDecl()).second)
        Relate(Relate, T);
  };
  if (Op == tok::coloncolon && Tok - Spelled.begin() >= 2 &&
      Tok[-2].kind() == tok::identifier) {
    // A nested dependent alias can have visible implementations. Trace
    // them to their declared types before looking up static members.
    auto *Qualifier = AST.getPreprocessor().getIdentifierInfo(Tok[-2].text(SM));
    for (auto *D : AST.VisibleMembers->lookup(Qualifier))
      if (auto *Alias = dyn_cast<TypedefNameDecl>(D)) {
        auto T = Alias->getUnderlyingType();
        Remember(T);
        Relate(Relate, T);
      }
  }
  if (Base) {
    auto Type = Base->getType();
    const Expr *Root = Base->IgnoreParenImpCasts();
    while (auto *M = dyn_cast<CXXDependentScopeMemberExpr>(Root)) {
      if (M->isImplicitAccess())
        break;
      Root = M->getBase()->IgnoreParenImpCasts();
    }
    if (Op == tok::period && Root != Base && Root->getType().isConstQualified())
      ConstObject = true;
    Relate(Relate, Root->getType());
    Relate(Relate, Type);
    Remember(Type);
    if (Type->isDependentType()) {
      auto Resolved = Resolver->resolveExprToType(Base);
      if (Op == tok::period)
        if (auto Result = implicitAccessorResult(Base, N, AST.getASTContext());
            !Result.isNull()) {
          Resolved = Result;
          ConstObject = Result.isConstQualified();
        }
      Remember(Resolved);
      if (!Resolved.isNull() &&
          (!Resolved->isDependentType() || Resolved->isTemplateTypeParmType() ||
           Resolved->getAs<DependentNameType>()))
        Type = Resolved;
      // A dependent alias such as Traits::string_type can have a concrete
      // implementation in the declarations visible from this header.
      if (auto *DN = Type->getAs<DependentNameType>()) {
        auto Aliases = AST.VisibleMembers->find(DN->getIdentifier());
        if (Aliases != AST.VisibleMembers->end())
          for (auto *D : Aliases->second)
            if (auto *Alias = dyn_cast<TypedefNameDecl>(D))
              if (SM.isWrittenInMainFile(SM.getExpansionLoc(D->getLocation())))
                Remember(Alias->getUnderlyingType());
      }
      rememberConditionTypes(N, Type, AST.getASTContext(), Remember);
      rememberDefaultTypes(N, Type, Remember);
    }
    // An element access can use a custom container's operator[] whose return
    // type is still written in a class template pattern. Remember those
    // element types before ranking visible members (for example a scan's
    // intermediate storage returns vector references).
    llvm::SmallVector<const Expr *, 2> ElementOperands;
    if (auto *Sub = dyn_cast<ArraySubscriptExpr>(Base->IgnoreParenImpCasts())) {
      ElementOperands.push_back(Sub->getLHS());
      ElementOperands.push_back(Sub->getRHS());
    } else if (auto *Op = dyn_cast<CXXOperatorCallExpr>(Base->IgnoreParenImpCasts());
               Op && Op->getOperator() == OO_Subscript) {
      if (Op->getNumArgs() > 0)
        ElementOperands.push_back(Op->getArg(0));
      if (Op->getNumArgs() > 1)
        ElementOperands.push_back(Op->getArg(1));
    }
    for (const Expr *RawElementBase : ElementOperands) {
      const Expr *ElementBase = RawElementBase->IgnoreParenImpCasts();
      QualType ElementOwner;
      if (auto *Ref = dyn_cast<DeclRefExpr>(ElementBase))
        if (auto *VD = dyn_cast<ValueDecl>(Ref->getDecl()))
          ElementOwner = VD->getType();
      if (ElementOwner.isNull()) {
        if (auto *DM = dyn_cast<CXXDependentScopeMemberExpr>(ElementBase);
            DM && DM->isImplicitAccess() && DM->getMember().isIdentifier())
          for (auto *D : AST.VisibleMembers->lookup(
                   DM->getMember().getAsIdentifierInfo()))
            if (auto *F = dyn_cast<FieldDecl>(D);
                F && F->getType()->isDependentType()) {
              ElementOwner = F->getType();
              break;
            }
      }
      if (ElementOwner.isNull())
        ElementOwner = Resolver->resolveExprToType(ElementBase);
      auto *ObjSpec = ElementOwner.isNull()
                          ? nullptr
                          : ElementOwner->getAs<TemplateSpecializationType>();
      if (!ObjSpec)
        continue;
      auto *ObjCT = dyn_cast_or_null<ClassTemplateDecl>(
          ObjSpec->getTemplateName().getAsTemplateDecl());
      if (!ObjCT)
        continue;
      auto RememberSubscript = [&](const CXXRecordDecl *RD) {
        if (!RD)
          return;
        if (const auto *Def = RD->getDefinition())
          RD = Def;
        auto OpName = AST.getASTContext()
                          .DeclarationNames.getCXXOperatorName(OO_Subscript);
        for (auto *D : RD->lookup(OpName)) {
          auto *M = dyn_cast<CXXMethodDecl>(D);
          if (!M)
            if (auto *FT = dyn_cast<FunctionTemplateDecl>(D))
              M = dyn_cast<CXXMethodDecl>(FT->getTemplatedDecl());
          if (!M || M->isDeleted() || M->getMinRequiredArguments() > 1)
            continue;
          auto RT = M->getReturnType().getNonReferenceType();
          if (auto *TS = RT->getAs<TemplateSpecializationType>();
              TS && TS->isTypeAlias())
            RT = TS->getAliasedType();
          Remember(RT);
        }
      };
      RememberSubscript(ObjCT->getTemplatedDecl());
      llvm::SmallVector<ClassTemplatePartialSpecializationDecl *, 4> Parts;
      ObjCT->getPartialSpecializations(Parts);
      for (auto *Part : Parts)
        RememberSubscript(Part);
    }
    const Expr *E = Base->IgnoreParenImpCasts();
    if (const auto *Ref = dyn_cast<DeclRefExpr>(E))
      if (auto *Var = dyn_cast<VarDecl>(Ref->getDecl()))
        if (auto *Init = Var->getInit())
          E = Init->IgnoreParenImpCasts();
    // In obj.inner.field, inner may itself be dependent even when its
    // declared record type is known. Look through the immediate field, not
    // through all template arguments of the outermost object.
    if (!Call && Op == tok::period && Receivers.empty())
      if (auto *M = dyn_cast<CXXDependentScopeMemberExpr>(E);
          M && M->getMember().isIdentifier()) {
        auto *Inner = M->getMember().getAsIdentifierInfo();
        for (auto *D : AST.VisibleMembers->lookup(Inner))
          if (auto *F = dyn_cast<FieldDecl>(D))
            Remember(F->getType());
      }
    // An auto& bound to pair.second can point at a private nested type
    // which is visible in the declared pair even in a dependent function.
    if (auto *M = dyn_cast<CXXDependentScopeMemberExpr>(E);
        M && !M->isImplicitAccess() && E != Base) {
      auto *Owner = M->getBase()->IgnoreParenImpCasts();
      Relate(Relate, Owner->getType());
      if (auto *Field = dyn_cast<CXXDependentScopeMemberExpr>(Owner))
        for (auto *D : Resolver->resolveMemberExpr(Field))
          if (auto *F = dyn_cast<FieldDecl>(D))
            Relate(Relate, F->getType());
    }
    if (auto *CE = dyn_cast<CallExpr>(E)) {
      auto *Callee = CE->getCallee()->IgnoreParenImpCasts();
      if (auto *Overloads = dyn_cast<UnresolvedMemberExpr>(Callee))
        for (auto *D : Overloads->decls())
          if (auto *MD = dyn_cast<CXXMethodDecl>(D->getUnderlyingDecl()))
            if (acceptsArguments(*MD, *CE))
              writtenResults(MD, Remember);
      if (auto *DR = dyn_cast<DeclRefExpr>(Callee))
        if (auto *FD = dyn_cast<FunctionDecl>(DR->getDecl()))
          writtenResults(FD, Remember);
      if (auto *U = dyn_cast<UnresolvedLookupExpr>(Callee))
        if (U->getNumDecls() == 1)
          if (auto *FT = dyn_cast<FunctionTemplateDecl>(*U->decls_begin()))
            writtenResults(FT->getTemplatedDecl(), Remember);
      // A range algorithm can be a function object. Its operator() has
      // a written result type even before overload resolution is complete.
      if (auto *Callable = dyn_cast_or_null<CXXRecordDecl>(
              Resolver->resolveTypeToTagDecl(Callee->getType()))) {
        if (auto *Def = Callable->getDefinition()) {
          auto OpCall =
              AST.getASTContext().DeclarationNames.getCXXOperatorName(OO_Call);
          for (auto *D : Def->lookup(OpCall)) {
            if (auto *FT = dyn_cast<FunctionTemplateDecl>(D))
              D = FT->getTemplatedDecl();
            if (auto *MD = dyn_cast<CXXMethodDecl>(D))
              if (acceptsArguments(*MD, *CE))
                Remember(MD->getReturnType());
          }
        }
      }
      if (auto *O = dyn_cast<OverloadExpr>(Callee))
        for (const auto &A : O->template_arguments())
          if (A.getArgument().getKind() == TemplateArgument::Type) {
            Remember(A.getArgument().getAsType());
            if (O->getName().isIdentifier() &&
                O->getName().getAsString() == "declval") {
              auto T = A.getArgument().getAsType();
              rememberConditionTypes(N, T, AST.getASTContext(), Remember);
              Relate(Relate, T);
            }
          }
      if (auto *M = dyn_cast<CXXDependentScopeMemberExpr>(Callee)) {
        auto Methods =
            AST.VisibleMembers->find(M->getMember().getAsIdentifierInfo());
        if (Methods != AST.VisibleMembers->end())
          for (auto *D : Methods->second)
            if (auto *MD = dyn_cast<CXXMethodDecl>(D))
              if (SM.isWrittenInMainFile(
                      SM.getExpansionLoc(D->getLocation())) &&
                  MD->getNumParams() == CE->getNumArgs()) {
                writtenResults(MD, Remember);
              }
      }
    }
  } else if (Discarded && Tok - Spelled.begin() >= 2 &&
             Tok[-2].kind() == tok::identifier) {
    if (auto Object = SpelledWord::touching(Tok[-2].location(), AST.getTokens(),
                                            AST.getLangOpts()))
      if (auto *P =
              dyn_cast_or_null<ValueDecl>(enclosingParameter(AST, *Object))) {
        Remember(P->getType());
        // In an erased assertion the initializer of a local auto variable
        // is still part of the AST. A single callee may already determine
        // its result type, even if an argument remains dependent.
        if (auto *V = dyn_cast<VarDecl>(P); V && V->getInit()) {
          auto *CE = dyn_cast<CallExpr>(V->getInit()->IgnoreParenImpCasts());
          auto *U = CE ? dyn_cast<UnresolvedLookupExpr>(
                             CE->getCallee()->IgnoreParenImpCasts())
                       : nullptr;
          if (U && U->getNumDecls() == 1)
            if (auto *F = (*U->decls_begin())->getAsFunction())
              Remember(F->getReturnType());
        }
        auto T = P->getType().getNonReferenceType();
        if (Op == tok::arrow && T->isPointerType())
          T = T->getPointeeType();
        else if (Op == tok::arrow) {
          auto Pointee = Resolver->getPointeeType(T);
          if (!Pointee.isNull())
            T = Pointee;
        }
        if (auto *Record = T->getAsCXXRecordDecl())
          if (auto *Def = Record->getDefinition()) {
            auto Direct = Def->lookup(ID);
            if (Direct.isSingleResult())
              return navigationCandidates(AST, {*Direct.begin()});
          }
        rememberDefaultTypes(N, P->getType(), Remember, P->getDeclContext());
      }
    auto *FieldName = AST.getPreprocessor().getIdentifierInfo(Tok[-2].text(SM));
    auto Fields = AST.VisibleMembers->find(FieldName);
    if (Fields != AST.VisibleMembers->end())
      for (auto *D : Fields->second)
        if (auto *F = dyn_cast<FieldDecl>(D))
          if (SM.isWrittenInMainFile(SM.getExpansionLoc(F->getLocation()))) {
            Remember(F->getType());
            rememberDefaultTypes(N, F->getType(), Remember,
                                 F->getDeclContext());
          }
  }

  if (Base && Receivers.empty() && Call) {
    // A reconstructed range can use a deduced class template. Only use
    // this weak hint when the receiver has no known type and the enclosing
    // constructor actually declares the queried member.
    for (auto *P = N; P; P = P->Parent) {
      if (P->ASTNode.get<CompoundStmt>())
        break;
      auto *Ctor = P->ASTNode.get<CXXUnresolvedConstructExpr>();
      if (!Ctor)
        continue;
      auto T = Ctor->getTypeAsWritten();
      if (auto *Deduced = T->getAs<DeducedTemplateSpecializationType>()) {
        if (auto *CT = dyn_cast_or_null<ClassTemplateDecl>(
                Deduced->getTemplateName().getAsTemplateDecl()))
          if (auto *Def = CT->getTemplatedDecl()->getDefinition())
            if (!Def->lookup(ID).empty())
              Related.insert(Def->getCanonicalDecl());
      } else if (auto *RD = dyn_cast_or_null<CXXRecordDecl>(
                     Resolver->resolveTypeToTagDecl(T))) {
        if (auto *Def = RD->getDefinition())
          if (!Def->lookup(ID).empty())
            Related.insert(Def->getCanonicalDecl());
      }
      break;
    }
  }
  // A qualified member of a template type parameter can be constrained by
  // the enclosing template's _Is_extents<Param> assertion to a specialization
  // of std::extents. Unrelated same-named members (e.g. mdspan::rank) are not
  // viable for that qualifier.
  bool RestrictToExtents = false;
  if (W.Text == "rank" && Op == tok::coloncolon &&
      Tok - Spelled.begin() >= 2 &&
      Tok[-1].kind() == tok::coloncolon && Tok[-2].kind() == tok::identifier) {
    StringRef Qualifier = Tok[-2].text(SM);
    auto HasExtentsAssertion = [&](const DeclContext *DC) {
      if (!DC)
        return false;
      for (const Decl *Child : DC->decls()) {
        auto *SA = dyn_cast<StaticAssertDecl>(Child);
        if (!SA)
          continue;
        std::string Text;
        llvm::raw_string_ostream OS(Text);
        SA->getAssertExpr()->printPretty(
            OS, nullptr, AST.getASTContext().getPrintingPolicy());
        if (StringRef(OS.str()).contains("_Is_extents<") &&
            StringRef(OS.str()).contains(Qualifier))
          return true;
      }
      return false;
    };
    // MSVC's _STL_INTERNAL_STATIC_ASSERT expands to nothing unless the
    // internal-check macro is enabled, so the written constraint is absent
    // from the AST. Read the original template body text as well.
    auto HasExtentsText = [&](const CXXRecordDecl *RD) {
      if (!RD || !RD->getBeginLoc().isValid() || !RD->getEndLoc().isValid())
        return false;
      StringRef Text = Lexer::getSourceText(
          CharSourceRange::getCharRange(RD->getBeginLoc(), RD->getEndLoc()),
          SM, AST.getLangOpts());
      return Text.contains("_Is_extents<") && Text.contains(Qualifier);
    };
    for (auto *P = N; P && !RestrictToExtents; P = P->Parent) {
      if (auto *RD = P->ASTNode.get<CXXRecordDecl>())
        RestrictToExtents = HasExtentsAssertion(RD);
      if (auto *FD = P->ASTNode.get<FunctionDecl>())
        RestrictToExtents =
            HasExtentsAssertion(FD->getDeclContext()) || RestrictToExtents;
    }
    if (!RestrictToExtents) {
      auto ContainsQuery = [&](const Decl *D) {
        if (!D)
          return false;
        SourceLocation Begin = SM.getExpansionLoc(D->getBeginLoc());
        SourceLocation End = SM.getExpansionLoc(D->getEndLoc());
        return Begin.isValid() && End.isValid() &&
               SM.isPointWithin(W.Location, Begin, End);
      };
      auto Visit = [&](auto &&Self, const Decl *D) -> void {
        if (!D || RestrictToExtents)
          return;
        if (auto *CT = dyn_cast<ClassTemplateDecl>(D)) {
          auto *RD = CT->getTemplatedDecl();
          if (RD)
            RD = RD->getDefinition();
          if (RD && ContainsQuery(RD))
            RestrictToExtents =
                HasExtentsAssertion(RD) || HasExtentsText(RD);
          return;
        }
        if (auto *RD = dyn_cast<CXXRecordDecl>(D)) {
          if (RD->isThisDeclarationADefinition() && ContainsQuery(RD))
            RestrictToExtents =
                HasExtentsAssertion(RD) || HasExtentsText(RD);
          return;
        }
        if (auto *DC = dyn_cast<DeclContext>(D))
          for (auto *Child : DC->decls())
            Self(Self, Child);
      };
      Visit(Visit, AST.getASTContext().getTranslationUnitDecl());
    }
  }
  SmallVector<const NamedDecl *, 8> Best;
  auto Operations = receiverOperations(N, Base);
  auto Width = Call ? atomicWidth(AST, Base) : std::nullopt;
  unsigned BestRank = 0;
  // A comparison with a scoped enumerator distinguishes fields of the
  // same name in unrelated result records.
  QualType ComparedEnum;
  if (Base && N && N->Parent && !Call) {
    if (auto *Op = N->Parent->ASTNode.get<BinaryOperator>();
        Op && Op->isEqualityOp()) {
      auto *Other = Op->getLHS() == N->ASTNode.get<Expr>() ? Op->getRHS()
                                                           : Op->getLHS();
      if (Other->getType()->isScopedEnumeralType())
        ComparedEnum = Other->getType();
    } else if (auto *CE = N->Parent->ASTNode.get<CXXOperatorCallExpr>();
               CE && CE->getNumArgs() == 2 &&
               (CE->getOperator() == OO_EqualEqual ||
                CE->getOperator() == OO_ExclaimEqual)) {
      auto *Other = CE->getArg(CE->getArg(0) == N->ASTNode.get<Expr>() ? 1 : 0);
      if (Other->getType()->isScopedEnumeralType())
        ComparedEnum = Other->getType();
    }
  }
  const bool BackingSequence = flatBackingSequence(AST, Tok);
  unsigned IncludedCandidateCount = 0;
  if (Base && Call) {
    for (auto *D : It->second)
      if (auto *M = dyn_cast<CXXMethodDecl>(D);
          M && M->getIdentifier() &&
          (!Invocation || acceptsArguments(*M, *Invocation)) &&
          !SM.isWrittenInMainFile(SM.getExpansionLoc(D->getLocation())))
        ++IncludedCandidateCount;
  }
  // A small set of included-library models can be a better match than an
  // unrelated helper declared in the current header for a template-parameter
  // receiver. If many included overloads exist, leave the local candidates
  // in place instead of flooding the bounded result set.
  bool PreferIncludedOverLocal =
      IncludedCandidateCount > 0 && IncludedCandidateCount <= 4;
  // A dependent member chain inherits its value category from the root
  // expression. Follow written member accesses to recover an explicit xvalue
  // (for example static_cast<Storage&&>(obj).field.member()) before selecting
  // ref-qualified overloads.
  const Expr *ValueBase = Base ? Base->IgnoreParenImpCasts() : nullptr;
  if (ValueBase) {
    const Expr *E = ValueBase;
    for (;;) {
      E = E->IgnoreParenImpCasts();
      if (auto *M = dyn_cast<CXXDependentScopeMemberExpr>(E)) {
        if (M->isImplicitAccess()) break;
        E = M->getBase();
      } else if (auto *M = dyn_cast<UnresolvedMemberExpr>(E)) {
        if (M->isImplicitAccess()) break;
        E = M->getBase();
      } else if (auto *M = dyn_cast<MemberExpr>(E)) {
        E = M->getBase();
      } else {
        break;
      }
    }
    ValueBase = E;
  }
  // static_cast<T&&>(arg) may collapse to T& after substitution. Neither
  // the cv qualification nor the value category is fixed in that case.
  const auto *Cast = dyn_cast_or_null<CXXStaticCastExpr>(ValueBase);
  const bool MayCollapse =
      Cast && Cast->getTypeAsWritten()->isRValueReferenceType() &&
      Cast->getTypeAsWritten().getNonReferenceType()->isTemplateTypeParmType();
  const bool BaseIsLValue = ValueBase && ValueBase->isLValue() && !MayCollapse;
  const bool BaseIsXValue = ValueBase && ValueBase->isXValue() && !MayCollapse;
  // A qualified call with no written object cannot select a non-static member
  // unless an enclosing non-static member function supplies the implicit
  // object. This matters for allocator_traits<...>::deallocate(...).
  bool QualifiedWithoutObject = Op == tok::coloncolon && !Base;
  if (QualifiedWithoutObject)
    for (auto *P = N; P; P = P->Parent)
      if (auto *MD = P->ASTNode.get<CXXMethodDecl>()) {
        if (!MD->isStatic())
          QualifiedWithoutObject = false;
        break;
      }
  for (auto *D : It->second) {
    auto *Record = dyn_cast<CXXRecordDecl>(D->getDeclContext());
    if (!Record || !D->getLocation().isValid() ||
        (BackingSequence && bitVector(*Record)))
      continue;
    if (RestrictToExtents && Record->getName() != "extents")
      continue;
    auto *Method = dyn_cast<CXXMethodDecl>(D);
    if (Method && QualifiedWithoutObject && !Method->isStatic())
      continue;
    if (Call != bool(Method) || (Designator && !isa<FieldDecl>(D)) ||
        (Op != tok::coloncolon && isa<TypedefNameDecl, TagDecl>(D)) ||
        (Op == tok::coloncolon && N && N->ASTNode.get<TypeLoc>() &&
         !isa<TypedefNameDecl, TagDecl>(D)) ||
        (TemplateID && !D->getDescribedTemplate()))
      continue;
    if (Method && Invocation) {
      if (!acceptsArguments(*Method, *Invocation))
        continue;
      if (ConstObject && !Method->isConst() && !Method->isStatic())
        continue;
    }
    auto Loc = SM.getExpansionLoc(D->getLocation());
    auto File = SM.getFileEntryRefForID(SM.getFileID(Loc));
    if (!File)
      continue;
    auto Header = Includes.getID(*File);
    bool Local = SM.isWrittenInMainFile(Loc);
    unsigned Depth = Local                             ? 0
                     : Header && Depths.count(*Header) ? Depths.lookup(*Header)
                                                       : UINT_MAX;
    if (Depth == UINT_MAX)
      continue;
    unsigned Rank = Depth == 0 ? 3 : Depth == 1 ? 2 : 1;
    if (Depth == 0 && PreferIncludedOverLocal && Base &&
        !isa<CXXThisExpr>(Base->IgnoreParenImpCasts())) {
      QualType Receiver = Base->getType();
      if (Receiver->isPointerType())
        Receiver = Receiver->getPointeeType();
      if (Receiver->isTemplateTypeParmType())
        Rank = 1;
    }
    if (Operations.size() >= 2 && Record->isThisDeclarationADefinition() &&
        llvm::all_of(Operations, [&](const IdentifierInfo *OpName) {
          return !Record->lookup(DeclarationName(OpName)).empty();
        }))
      Rank = 8;
    for (auto *Parent = Record; Parent;
         Parent = dyn_cast<CXXRecordDecl>(Parent->getDeclContext()))
      if (Related.contains(Parent->getCanonicalDecl())) {
        Rank = 8;
        break;
      }
    if (auto *Spec = dyn_cast<ClassTemplateSpecializationDecl>(Record)) {
      if (Width && Record->getIdentifier() && Record->isInStdNamespace() &&
          (Record->getName() == "_Atomic_storage" ||
           Record->getName() == "_Atomic_integral") &&
          Spec->getTemplateArgs().size() == 2) {
        auto &Arg = Spec->getTemplateArgs()[1];
        if (Arg.getKind() == TemplateArgument::Integral &&
            Arg.getAsIntegral().getLimitedValue() == *Width)
          Rank = 12;
      }
      if (auto *Primary = Spec->getSpecializedTemplate()
                              ->getTemplatedDecl()
                              ->getCanonicalDecl();
          Receivers.contains(Primary))
        Rank = 10;
      else if (Related.contains(Primary))
        Rank = 8;
    }
    if (Receivers.contains(Record->getCanonicalDecl()))
      Rank = 10;
    else if (Local && SM.isPointWithin(W.Location, Record->getBeginLoc(),
                                       Record->getEndLoc())) {
      // A wrapper calling the identically named method of a contained
      // object is not a recursive call on this.
      if (Method && !Base && Discarded &&
          !(Op == tok::arrow && Tok - Spelled.begin() >= 2 &&
            Tok[-2].kind() == tok::kw_this))
        continue;
      if (isa<FieldDecl>(D) && Base && Op == tok::arrow &&
          !isa<CXXThisExpr>(Base->IgnoreParenImpCasts()) &&
          !Related.contains(Record->getCanonicalDecl())) {
        // A dependent pointer can be a link to the enclosing node or
        // owner. A known different receiver still takes precedence.
        bool Outer = false;
        for (auto *P = N; P; P = P->Parent)
          if (auto *Method = P->ASTNode.get<CXXMethodDecl>()) {
            Outer = Method->isStatic() || Method->getParent() != Record;
            break;
          }
        if (!Outer || !Base->getType()->isDependentType() || !Receivers.empty())
          continue;
      }
      if (Method && Base && !isa<CXXThisExpr>(Base->IgnoreParenImpCasts())) {
        auto *Ref = dyn_cast<DeclRefExpr>(Base->IgnoreParenImpCasts());
        if (!Ref || !isa<ParmVarDecl>(Ref->getDecl()) ||
            Ref->getType()->isTemplateTypeParmType() || Operations.size() >= 2)
          continue;
      }
      Rank = std::max(Rank, 7u);
    }
    if (auto *CT = Record->getDescribedClassTemplate())
      for (auto *R : Receivers)
        if (const auto *Spec = dyn_cast<ClassTemplateSpecializationDecl>(R))
          if (Spec->getSpecializedTemplate()->getCanonicalDecl() ==
              CT->getCanonicalDecl())
            Rank = std::max(Rank, 10u);
    if (Op == tok::arrow && isa<FieldDecl>(D))
      if (auto *Alias =
              dyn_cast<TypedefType>(cast<FieldDecl>(D)->getType().getTypePtr()))
        if (Alias->getDecl()->getDeclContext() == Record)
          ++Rank;
    if (Method && Base && Method->isStatic())
      Rank = Rank * 4 + 1;
    if (Method && Base && !Method->isStatic()) {
      auto Object = Base->getType();
      if (Op == tok::arrow && Object->isPointerType())
        Object = Object->getPointeeType();
      if (Object.isVolatileQualified() && !Method->isVolatile())
        continue;
      if (Op == tok::period &&
          ((BaseIsLValue && Method->getRefQualifier() == RQ_RValue) ||
           (BaseIsXValue && Method->getRefQualifier() == RQ_LValue)))
        continue;
      if (!Object->isDependentType() || !Receivers.empty() ||
          Object->isTemplateTypeParmType())
        Rank =
            Rank * 4 +
            (Method->isConst() == (ConstObject || Object.isConstQualified())) *
                2 +
            (Method->isVolatile() == Object.isVolatileQualified());
      else
        Rank = Rank * 4 + !Method->isVolatile();
    }
    if (!ComparedEnum.isNull())
      if (auto *F = dyn_cast<FieldDecl>(D))
        if (AST.getASTContext().hasSameUnqualifiedType(F->getType(),
                                                      ComparedEnum))
          ++Rank;
    if (Rank > BestRank) {
      BestRank = Rank;
      Best.clear();
    }
    if (Rank == BestRank)
      Best.push_back(D);
  }
  if (Best.empty())
    return indexedSDKMembers(AST, Index, W.Text, Call);
  if (Call && Base && Best.size() > 5 &&
      (W.Text == "ok" || W.Text == "month") &&
      llvm::all_of(Best, [&](const NamedDecl *D) {
        const auto *NS =
            dyn_cast<NamespaceDecl>(D->getDeclContext()->getParent());
        return NS && NS->isInStdNamespace() && NS->getIdentifier() &&
               NS->getName() == "chrono";
      }))
    return navigationCandidates(AST, Best, 16);
  if (Call && Base && Invocation && Invocation->getNumArgs() == 1 &&
      W.Text == "_On_dynamic_width" && Best.size() > 1) {
    auto &Ctx = AST.getASTContext();
    auto T = Invocation->getArg(0)->getType().getNonReferenceType();
    if (!T->isDependentType())
      llvm::erase_if(Best, [&](const NamedDecl *D) {
        auto *FD = dyn_cast<FunctionDecl>(D);
        return FD && FD->getNumParams() == 1 &&
               !FD->getParamDecl(0)->getType()->isDependentType() &&
               !Ctx.hasSameUnqualifiedType(
                   T, FD->getParamDecl(0)->getType().getNonReferenceType());
      });
  }
  if (Invocation && Best.size() == 2)
    if (auto *Drop = inferiorAccessor(Best[0], Best[1], N, *Invocation, AST))
      llvm::erase(Best, Drop);
  // A partial specialization with several constrained overloads can match
  // the same dependent expression. Prefer the primary's declared interface
  // while the actual template argument is unknown.
  if (!MayCollapse && Best.size() > 5 && !Receivers.empty()) {
    SmallVector<const NamedDecl *, 8> Primary;
    for (auto *D : Best) {
      auto *RD = cast<CXXRecordDecl>(D->getDeclContext());
      if (Receivers.contains(RD->getCanonicalDecl()))
        Primary.push_back(D);
    }
    if (!Primary.empty())
      Best = std::move(Primary);
  }
  if (!MayCollapse && Best.size() > 5 && Base && Call && Receivers.empty()) {
    auto T = Base->getType();
    if (Op == tok::arrow && T->isPointerType())
      T = T->getPointeeType();
    llvm::erase_if(Best, [&](const NamedDecl *D) {
      auto *MD = cast<CXXMethodDecl>(D);
      return !MD->isStatic() &&
             MD->isConst() != (ConstObject || T.isConstQualified());
    });
  }
  // Several partial specializations may implement the same operation.
  // A single class template is still a bounded family of navigation targets.
  const ClassTemplateDecl *Family = nullptr;
  for (auto *D : Best) {
    auto *Owner = cast<CXXRecordDecl>(D->getDeclContext());
    auto *Specialization = dyn_cast<ClassTemplateSpecializationDecl>(Owner);
    auto *CT = Specialization ? Specialization->getSpecializedTemplate()
                              : Owner->getDescribedClassTemplate();
    if (!CT || (Family && Family != CT->getCanonicalDecl())) {
      Family = nullptr;
      break;
    }
    Family = CT->getCanonicalDecl();
  }
  bool KnownResults = !Call && !Receivers.empty() &&
      llvm::all_of(Best, [&](const NamedDecl *D) {
        return Receivers.contains(cast<CXXRecordDecl>(D->getDeclContext())->getCanonicalDecl());
      });
  // A dependent trait can be a nested alias (including one in a discarded
  // assertion). Follow bool_constant/false_type back to integral_constant
  // rather than offering every static 'value' visible in this header.
  if (Best.size() > 1 && Op == tok::coloncolon && W.Text == "value" &&
      Tok - Spelled.begin() >= 4 &&
      (Tok[-2].kind() == tok::greater ||
       Tok[-2].kind() == tok::greatergreater)) {
    auto *Q = qualifierToken(Spelled.begin(), Tok - 2);
    if (Q->kind() == tok::identifier) {
      auto *Trait = AST.getPreprocessor().getIdentifierInfo(Q->text(SM));
      for (auto *D : AST.VisibleMembers->lookup(Trait)) {
        auto *Alias = dyn_cast<TypedefNameDecl>(D);
        if (!Alias)
          continue;
        auto T = Alias->getUnderlyingType().getCanonicalType();
        auto *R = dyn_cast_or_null<CXXRecordDecl>(
            Resolver->resolveTypeToTagDecl(T));
        if (!R || !R->isInStdNamespace() || !R->getIdentifier() ||
            R->getName() != "integral_constant")
          continue;
        for (auto *V : Best)
          if (auto *RD = dyn_cast<CXXRecordDecl>(V->getDeclContext());
              RD && RD->isInStdNamespace() && RD->getIdentifier() &&
              RD->getName() == R->getName())
            return navigationCandidates(AST, {V});
      }
    }
  }
  auto Results =
      navigationCandidates(AST, Best, (Family || KnownResults) ? 12 : 5);
  // A dependent allocator receiver may be any standard allocator model. The
  // concrete examples and evidence cover allocator and polymorphic_allocator;
  // scoped_allocator_adaptor also satisfies the allocator requirements and
  // forwards the same dependent calls. Add matching library models with the
  // observed argument count, and keep the concrete candidates already found.
  if (AST.Library && Invocation && !Best.empty() &&
      (W.Text == "allocate" || W.Text == "deallocate") &&
      Base && Base->getType()->isDependentType()) {
    auto Models = AST.Library->Models.find(W.Text);
    if (Models != AST.Library->Models.end()) {
      for (const auto &M : Models->second) {
        bool PublicAllocator =
            M.Owner == "allocator" || M.Owner == "polymorphic_allocator" ||
            M.Owner == "scoped_allocator_adaptor";
        if (!PublicAllocator || !(M.Features & LibraryModel::Allocator) ||
            M.Static || Invocation->getNumArgs() < M.MinArgs ||
            Invocation->getNumArgs() > M.MaxArgs)
          continue;
        if (llvm::any_of(Results, [&](const LocatedSymbol &S) {
              return S.PreferredDeclaration == M.Symbol.PreferredDeclaration;
            }))
          continue;
        Results.push_back(M.Symbol);
      }
    }
  }
  return Results;
}

// A replacement list is rescanned when expanded. A macro introduced
// later in the header can therefore be used here. Limit this fallback to
// tokens in an actual definition, never a parameter, paste or stringize.
static std::optional<LocatedSymbol>
lateMacroInBody(ParsedAST &AST, const syntax::Token &Tok) {
  auto &PP = AST.getPreprocessor();
  auto &SM = PP.getSourceManager();
  auto *ID = PP.getIdentifierInfo(Tok.text(SM));
  auto *MI = PP.getMacroInfo(ID);
  if (!MI || !SM.isBeforeInTranslationUnit(Tok.location(),
                                           MI->getDefinitionLoc()))
    return std::nullopt;
  auto Tokens = AST.getTokens().spelledTokens(SM.getMainFileID());
  auto *Begin = &Tok;
  while (Begin != Tokens.begin() &&
         (Begin[-1].kind() != tok::hash || Begin->text(SM) != "define"))
    --Begin;
  if (Begin == Tokens.begin() || &Tok - Begin < 2 ||
      Begin->text(SM) != "define" || Begin[1].kind() != tok::identifier)
    return std::nullopt;
  auto *Owner = PP.getMacroDefinitionAtLoc(
      PP.getIdentifierInfo(Begin[1].text(SM)),
      Begin[1].location().getLocWithOffset(1)).getMacroInfo();
  if (!Owner || Owner->getParameterNum(ID) >= 0 ||
      Owner->getDefinitionLoc() != Begin[1].location())
    return std::nullopt;
  auto Body = Owner->tokens();
  for (unsigned I = 0; I < Body.size(); ++I) {
    if (Body[I].getLocation() != Tok.location())
      continue;
    if ((I && Body[I - 1].isOneOf(tok::hash, tok::hashhash)) ||
        (I + 1 < Body.size() && Body[I + 1].is(tok::hashhash)))
      return std::nullopt;
    if (auto Loc = makeLocation(AST.getASTContext(), MI->getDefinitionLoc(),
                                AST.tuPath()))
      return LocatedSymbol{ID->getName().str(), *Loc, *Loc,
                           getSymbolID(ID->getName(), MI, SM)};
  }
  return std::nullopt;
}

// An annotation macro can discard the whole call before it has a CallExpr.
// Count only unambiguous arguments, respecting nested calls and initializers.
static std::optional<unsigned>
discardedCallArity(ArrayRef<syntax::Token> Tail) {
  if (Tail.empty() || Tail.front().kind() != tok::l_paren)
    return std::nullopt;
  unsigned Depth = 0, Count = 0;
  for (const auto &T : Tail.drop_front()) {
    if (T.kind() == tok::r_paren && !Depth)
      return Count;
    if (!Count)
      Count = 1;
    switch (T.kind()) {
    case tok::l_paren:
    case tok::l_square:
    case tok::l_brace:
      ++Depth;
      break;
    case tok::r_paren:
    case tok::r_square:
    case tok::r_brace:
      if (!Depth)
        return std::nullopt;
      --Depth;
      break;
    case tok::comma:
      if (!Depth)
        ++Count;
      break;
    case tok::less:
    case tok::ellipsis:
    case tok::semi:
      return std::nullopt;
    default:
      break;
    }
  }
  return std::nullopt;
}

// Macro arguments removed by annotations and dependent using-declarations
// can lack a reference node. Search only the declaration enclosing the use.
static std::vector<LocatedSymbol> lexicalSDKName(ParsedAST &AST,
                                                 const SpelledWord &W) {
  auto &SM = AST.getSourceManager();
  auto *ID = AST.getPreprocessor().getIdentifierInfo(W.Text);
  SmallVector<const NamedDecl *> Found;
  auto Spelled = AST.getTokens().spelledTokens(SM.getMainFileID());
  auto *T = W.SpelledToken;
  if (!T)
    return {};
  // No expression survives a disabled assertion. For a zero-argument
  // atomic load on a named field, use the instantiated field type's
  // inherited non-volatile overload, not a same-name volatile wrapper.
  if (W.Text == "load" && T - Spelled.begin() >= 3 &&
      Spelled.end() - T > 2 && T[1].kind() == tok::l_paren &&
      T[2].kind() == tok::r_paren && T[-1].kind() == tok::period &&
      T[-2].kind() == tok::identifier && T[-3].kind() == tok::arrow) {
    if (!AST.VisibleMembers)
      collectVisibleMembers(AST);
    auto *FieldID = AST.getPreprocessor().getIdentifierInfo(T[-2].text(SM));
    const FieldDecl *Field = nullptr;
    for (auto *D : AST.VisibleMembers->lookup(FieldID))
      if (auto *F = dyn_cast<FieldDecl>(D);
          F && SM.isWrittenInMainFile(F->getLocation())) {
        if (Field)
          return {};
        Field = F;
      }
    if (Field && !Field->getType().isVolatileQualified()) {
      auto *RD = Field->getType()->getAsCXXRecordDecl();
      if (RD && RD->hasDefinition() && RD->isInStdNamespace() &&
          RD->getIdentifier() && RD->getName() == "atomic") {
        for (auto *D : RD->getDefinition()->lookup(ID)) {
          auto *M = dyn_cast<CXXMethodDecl>(D->getUnderlyingDecl());
          if (M && !M->isVolatile() && !M->isDeleted() &&
              !M->getMinRequiredArguments())
            Found.push_back(M);
        }
        if (Found.size() == 1)
          return navigationCandidates(AST, Found);
        Found.clear();
      }
    }
  }
  // A discarded qualification can still be checked against the lexical
  // namespace. Do not bind a field of the enclosing class by spelling.
  if (Spelled.end() - T > 2 && T[1].kind() == tok::coloncolon &&
      T[2].kind() == tok::identifier) {
    // The macro removed the tokens, but the nearest enclosing namespace
    // still has a real lookup table. Reopenings share a canonical namespace.
    const NamespaceDecl *Inner = nullptr;
    auto FindScope = [&](auto &&Self, const Decl *D) -> void {
      if (!D || !isa<NamespaceDecl, LinkageSpecDecl, ExportDecl>(D) ||
          !SM.isPointWithin(W.Location, SM.getExpansionLoc(D->getBeginLoc()),
                            SM.getExpansionLoc(D->getEndLoc())))
        return;
      if (auto *NS = dyn_cast<NamespaceDecl>(D))
        Inner = NS;
      for (auto *Child : cast<DeclContext>(D)->decls())
        Self(Self, Child);
    };
    for (auto *D : AST.getLocalTopLevelDecls())
      FindScope(FindScope, D);
    for (const DeclContext *Scope = Inner; Scope; Scope = Scope->getParent()) {
      auto Names = Scope->lookup(ID);
      if (Names.empty())
        continue;
      if (Names.isSingleResult())
        if (auto *NS = dyn_cast<NamespaceDecl>(*Names.begin()))
          if (!NS->lookup(AST.getPreprocessor().getIdentifierInfo(
                  T[2].text(SM))).empty())
            return navigationCandidates(AST, {NS->getCanonicalDecl()});
      break;
    }
    // Resolve NS::Type from the type, not from unrelated reopened namespaces.
    if (!AST.VisibleMembers)
      collectVisibleMembers(AST);
    auto *TypeName = AST.getPreprocessor().getIdentifierInfo(T[2].text(SM));
    for (auto *D : AST.VisibleMembers->lookup(TypeName))
      if (auto *RD = dyn_cast<CXXRecordDecl>(D);
          RD && RD->isCompleteDefinition())
        if (auto *NS = dyn_cast<NamespaceDecl>(RD->getDeclContext());
            NS && NS->getIdentifier() == ID &&
            SM.isInSystemHeader(RD->getLocation()))
          Found.push_back(NS);
    if (Found.size() == 1)
      return navigationCandidates(AST, Found);
    Found.clear();
  }
  if (T != Spelled.begin() && T[-1].kind() == tok::coloncolon) {
    if (T - Spelled.begin() < 2 || T[-2].kind() != tok::identifier ||
        T + 1 == Spelled.end() || T[1].kind() != tok::coloncolon)
      return {};
    if (!AST.VisibleMembers)
      collectVisibleMembers(AST);
    for (auto *D : AST.VisibleMembers->lookup(ID))
      if (auto *RD = dyn_cast<CXXRecordDecl>(D);
          RD && RD->isCompleteDefinition())
        if (auto *NS = dyn_cast<NamespaceDecl>(RD->getDeclContext());
            NS && NS->getIdentifier() && NS->getName() == T[-2].text(SM) &&
            SM.isInSystemHeader(RD->getLocation()))
          Found.push_back(RD);
    return Found.size() == 1 ? navigationCandidates(AST, Found)
                             : std::vector<LocatedSymbol>();
  }
  if (T != Spelled.begin() &&
      (T[-1].kind() == tok::period || T[-1].kind() == tok::arrow))
    return {};
  // An unqualified parameter hides a same-name field even if a disabled
  // assertion removed the reference from the AST.
  if (auto *P = dyn_cast_or_null<ParmVarDecl>(enclosingParameter(AST, W)))
    return navigationCandidates(AST, {P});
  bool UsingBase = false;
  auto Arity = discardedCallArity(Spelled.drop_front(T - Spelled.begin() + 1));
  auto Visit = [&](auto &&Self, const Decl *D) -> void {
    if (!D || D->isImplicit() || D->isInvalidDecl() ||
        !SM.isPointWithin(W.Location, SM.getExpansionLoc(D->getBeginLoc()),
                          SM.getExpansionLoc(D->getEndLoc())))
      return;
    if (auto *TD = dyn_cast<TemplateDecl>(D))
      D = TD->getTemplatedDecl();
    if (!D)
      return;
    if (auto *RD = dyn_cast<CXXRecordDecl>(D);
        RD && RD->isCompleteDefinition()) {
      SmallVector<const NamedDecl *> Here;
      for (auto *Member : RD->lookup(ID)) {
        if (isa<UnresolvedUsingValueDecl>(Member)) {
          UsingBase = true;
          continue;
        }
        if (auto *FD = Member->getAsFunction();
            FD && Arity && !acceptsArguments(*FD, *Arity))
          continue;
        if (!Member->isImplicit() && !Member->isInvalidDecl() &&
            Member->getLocation() != W.Location) {
          if (auto *Alias = dyn_cast<TypeAliasTemplateDecl>(Member))
            Here.push_back(Alias->getTemplatedDecl());
          else
            Here.push_back(Member);
        }
      }
      if (!Here.empty())
        Found = std::move(Here);
    }
    if (isa<NamespaceDecl, LinkageSpecDecl, CXXRecordDecl, ExportDecl>(D))
      for (auto *Child : cast<DeclContext>(D)->decls())
        Self(Self, Child);
  };
  for (auto *D : AST.getLocalTopLevelDecls())
    Visit(Visit, D);
  if (UsingBase && Found.empty()) {
    if (!AST.VisibleMembers)
      collectVisibleMembers(AST);
    for (auto *D : AST.VisibleMembers->lookup(ID))
      if (auto *M = dyn_cast<CXXMethodDecl>(D);
          M && M->getAccess() == AS_public && !M->isImplicit() &&
          SM.isWrittenInMainFile(M->getLocation()) &&
          SM.isBeforeInTranslationUnit(M->getLocation(), W.Location))
        Found.push_back(M);
    if (Found.size() != 1)
      return {};
  }
  return navigationCandidates(AST, Found);
}

// At the leading edge of a parameter type SelectionTree may choose the
// enclosing record or alias. Only accept an explicit reference at this token.
static std::vector<LocatedSymbol> exactSDKReference(ParsedAST &AST,
                                                    const syntax::Token &Tok) {
  auto &SM = AST.getSourceManager();
  auto Word =
      SpelledWord::touching(Tok.location(), AST.getTokens(), AST.getLangOpts());
  if (!Word || !Word->LikelyIdentifier || !Word->ExpandedToken)
    return {};
  auto Name = Tok.text(SM);
  if (auto *Param = enclosingParameter(AST, *Word))
    return navigationCandidates(AST, {Param});
  auto Begin = SM.getFileOffset(Tok.location());
  auto Sel = SelectionTree::createRight(AST.getASTContext(), AST.getTokens(),
                                        Begin, Begin + Tok.length());
  SmallVector<const NamedDecl *> Found;
  for (auto *N = Sel.commonAncestor(); N; N = N->Parent) {
    auto *D = N->ASTNode.get<Decl>();
    if (!D || isa<NamespaceDecl, TranslationUnitDecl, LinkageSpecDecl>(D))
      continue;
    if (auto *Alias = dyn_cast<NamespaceAliasDecl>(D))
      if (Alias->getTargetNameLoc() == Tok.location())
        return navigationCandidates(
            AST, {Alias->getNamespace()->getCanonicalDecl()});
    findExplicitReferences(
        D,
        [&](ReferenceLoc R) {
          if (R.NameLoc == Tok.location() && !R.IsDecl)
            for (auto *Target : R.Targets)
              if (Target->getIdentifier() && Target->getName() == Name)
                Found.push_back(Target->getUnderlyingDecl());
        },
        AST.getHeuristicResolver());
    break;
  }
  if (Found.empty()) {
    if (!AST.VisibleMembers)
      collectVisibleMembers(AST);
    auto *ID = AST.getPreprocessor().getIdentifierInfo(Name);
    for (auto *D : AST.VisibleMembers->lookup(ID))
      if (isa<TypeDecl>(D) && D->getDeclContext()->isFileContext() &&
          SM.isBeforeInTranslationUnit(D->getLocation(), Tok.location()))
        Found.push_back(D);
  }
  return navigationCandidates(AST, Found);
}

// An affirmative static_assert(Trait<T>::flag) rules out a false primary.
// Only include complete explicit specializations whose flag evaluates true.
static std::vector<LocatedSymbol> assertedTrait(ParsedAST &AST,
                                                const syntax::Token &Tok) {
  auto &SM = AST.getSourceManager();
  unsigned Begin = SM.getFileOffset(Tok.location());
  auto Sel = SelectionTree::createRight(AST.getASTContext(), AST.getTokens(),
                                        Begin, Begin + Tok.length());
  auto *Node = Sel.commonAncestor();
  auto *Ref = Node ? Node->ASTNode.get<DependentScopeDeclRefExpr>() : nullptr;
  if (!Ref || Ref->getLocation() != Tok.location())
    return {};
  while (Node && !Node->ASTNode.get<StaticAssertDecl>())
    Node = Node->Parent;
  if (!Node || Node->ASTNode.get<StaticAssertDecl>()
                       ->getAssertExpr()
                       ->IgnoreParenImpCasts() != Ref)
    return {};
  auto Qual = Ref->getQualifier();
  if (Qual.getKind() != NestedNameSpecifier::Kind::Type)
    return {};
  auto *Spec = Qual.getAsType()->getAs<TemplateSpecializationType>();
  if (!Spec)
    return {};
  auto *CT = dyn_cast_or_null<ClassTemplateDecl>(
      Spec->getTemplateName().getAsTemplateDecl());
  if (!CT)
    return {};
  auto *Primary = CT->getTemplatedDecl()->getDefinition();
  if (!Primary)
    return {};
  auto Candidates = Primary->lookup(Ref->getDeclName());
  if (!Candidates.isSingleResult())
    return {};
  auto *Default = dyn_cast<EnumConstantDecl>(*Candidates.begin());
  if (!Default || !Default->getInitExpr())
    return {};
  // An enum nested in a dependent class may have a deferred underlying type.
  // Evaluate its written initializer, not the provisional enumerator value.
  const auto *Initializer = Default->getInitExpr()->IgnoreParenImpCasts();
  if (Initializer->isValueDependent())
    return {};
  auto Value = Initializer->getIntegerConstantExpr(AST.getASTContext());
  if (!Value)
    return {};
  // If the primary already satisfies the assertion there is no evidence
  // for choosing one of its explicit specializations instead.
  if (!Value->isZero())
    return navigationCandidates(AST, {Default});
  SmallVector<const NamedDecl *> Found;
  for (auto *S : CT->specializations()) {
    if (S->getSpecializationKind() != TSK_ExplicitSpecialization ||
        !S->getDefinition())
      continue;
    for (auto *Member : S->getDefinition()->lookup(Ref->getDeclName()))
      if (auto *V = dyn_cast<EnumConstantDecl>(Member))
        if (!V->getInitVal().isZero())
          Found.push_back(V);
  }
  return navigationCandidates(AST, Found, 32);
}

// SelectionTree can stop at the surrounding declarator (e.g. a function
// pointer alias), or at a macro when one argument is used more than once.
// Use the same explicit AST references as semantic highlighting. Restrict
// the walk to the enclosing declaration and require an exact spelling.
static std::vector<LocatedSymbol>
explicitTypeOrEnumerator(ParsedAST &AST, const syntax::Token *Tok) {
  const auto &SM = AST.getSourceManager();
  auto Tokens = AST.getTokens().spelledTokens(SM.getMainFileID());
  if (Tok != Tokens.begin() &&
      (Tok[-1].kind() == tok::period || Tok[-1].kind() == tok::arrow))
    return {};
  llvm::SmallVector<const NamedDecl *> Found;
  for (const auto *D : AST.getLocalTopLevelDecls()) {
    auto Range = SM.getExpansionRange(D->getSourceRange());
    if (Range.isInvalid() ||
        !SM.isPointWithin(Tok->location(), Range.getBegin(), Range.getEnd()))
      continue;
    findExplicitReferences(D, [&](ReferenceLoc R) {
      if (R.IsDecl || R.NameLoc.isInvalid() ||
          SM.getSpellingLoc(R.NameLoc) != Tok->location())
        return;
      for (const auto *Target : R.Targets)
        if (isa<TypeDecl, EnumConstantDecl>(Target) && Target->getIdentifier() &&
            Target->getName() == Tok->text(SM))
          Found.push_back(Target);
    }, AST.getHeuristicResolver());
  }
  return navigationCandidates(AST, Found);
}

// An interface declares its own module. There is no NamedDecl to look up
// here, and a namespace matching one of the components is unrelated.
static bool isModuleDeclarationName(ParsedAST &AST, const syntax::Token *Tok) {
  const auto *M = AST.getASTContext().getCurrentNamedModule();
  if (!M || !M->isInterfaceOrPartition() || M->DefinitionLoc.isInvalid())
    return false;
  const auto &SM = AST.getSourceManager();
  auto Tokens = AST.getTokens().spelledTokens(SM.getMainFileID());
  while (Tok - Tokens.begin() >= 2 &&
         (Tok[-1].kind() == tok::period || Tok[-1].kind() == tok::colon))
    Tok -= 2;
  return Tok != Tokens.begin() && Tok[-1].location() == M->DefinitionLoc;
}

// C++ named imports record only the first identifier, even for dotted
// names. Use the module Clang loaded, not a textual match on a namespace.
static std::optional<LocatedSymbol>
namedModuleTarget(ParsedAST &AST, const syntax::Token *Tok) {
  const auto &SM = AST.getSourceManager();
  auto Tokens = AST.getTokens().spelledTokens(SM.getMainFileID());
  while (Tok - Tokens.begin() >= 2 && Tok[-1].kind() == tok::period)
    Tok -= 2;
  // Sema also emits an implicit ImportDecl for a primary implementation.
  if (Tok == Tokens.begin() ||
      (Tok[-1].text(SM) != "import" && Tok[-1].text(SM) != "module"))
    return std::nullopt;
  for (const auto *Import : AST.getASTContext().local_imports()) {
    if (Import->getIdentifierLocs().empty() ||
        Import->getIdentifierLocs().front() != Tok->location())
      continue;
    const auto *M = Import->getImportedModule();
    if (!M || !M->isNamedModule() || M->DefinitionLoc.isInvalid())
      continue;
    auto Next = Lexer::findNextToken(M->DefinitionLoc, SM, AST.getLangOpts());
    if (!Next)
      continue;
    auto Start = Next->getLocation();
    auto L = makeLocation(AST.getASTContext(), Start, AST.tuPath());
    if (!L)
      continue;
    // Module components may be separated by whitespace or comments.
    StringRef Remaining = M->Name;
    while (Next) {
      auto Spelling = Lexer::getSpelling(*Next, SM, AST.getLangOpts());
      if (Spelling.empty() || !Remaining.consume_front(Spelling))
        break;
      if (Remaining.empty()) {
        L->range.end = sourceLocToPosition(SM, Next->getEndLoc());
        return LocatedSymbol{M->Name, *L, *L, {}};
      }
      Next = Lexer::findNextToken(Next->getLocation(), SM, AST.getLangOpts());
    }
  }
  return std::nullopt;
}

std::vector<LocatedSymbol> locateSymbolAt(ParsedAST &AST, Position Pos,
                                          const SymbolIndex *Index) {
  const auto &SM = AST.getSourceManager();
  auto MainFilePath = AST.tuPath();

  auto CurLoc = sourceLocationInMainFile(SM, Pos);
  if (!CurLoc) {
    elog("locateSymbolAt failed to convert position to source location: {0}",
         CurLoc.takeError());
    return {};
  }

  const syntax::Token *TouchedIdentifier = nullptr;
  auto TokensTouchingCursor =
      syntax::spelledTokensTouching(*CurLoc, AST.getTokens());
  // An #elif condition can be short-circuited by a preceding #if. It and
  // disabled SDK invocations can still name a currently defined macro.
  // Never run AST or nearby-word fallback in the skipped body.
  for (const auto &Skipped : AST.getMacros().SkippedRanges) {
    if (Skipped.start.line >= Pos.line || Pos.line >= Skipped.end.line)
      continue;
    auto Prefix = sourcePrefix(*CurLoc, SM).rsplit('\n').second.ltrim();
    if ((Prefix.consume_front("#") && Prefix.ltrim().starts_with("elif")) ||
        systemHeader(AST))
      for (const syntax::Token &Tok : TokensTouchingCursor)
        if (Tok.kind() == tok::identifier)
          if (auto M = locateMacroReferent(Tok, AST, MainFilePath))
            return {*std::move(M)};
    return {};
  }
  if (auto File = locateFileReferent(Pos, AST, MainFilePath))
    return {std::move(*File)};
  for (const syntax::Token &Tok : TokensTouchingCursor) {
    // The MS extension is an operator with no declaration. Do not retry
    // on the adjacent '(' of the outer call when the cursor is on it.
    if (Tok.kind() == tok::kw___uuidof)
      return {};
    if (Tok.kind() == tok::identifier) {
      if (AST.getLangOpts().CPlusPlusModules && isModuleDeclarationName(AST, &Tok))
        return {};
      bool Predefined = false;
      if (auto Macro = locateMacroReferent(Tok, AST, MainFilePath, &Predefined))
        // Don't look at the AST or index if we have a macro result.
        // (We'd just return declarations referenced from the macro's
        // expansion.)
        return {*std::move(Macro)};

      // A predefined macro can expand to a literal with no file-backed
      // definition. Never redirect it to the declaration containing it.
      if (Predefined && systemHeader(AST))
        return {};

      TouchedIdentifier = &Tok;
      break;
    }

    if (Tok.kind() == tok::kw_auto || Tok.kind() == tok::kw_decltype) {
      // go-to-definition on auto should find the definition of the deduced
      // type, if possible
      if (auto Deduced =
              getDeducedType(AST.getASTContext(), AST.getHeuristicResolver(),
                             Tok.location())) {
        auto LocSym = locateSymbolForType(AST, *Deduced, Index);
        if (!LocSym.empty())
          return LocSym;
      }
    }
  }

  if (TouchedIdentifier && AST.getLangOpts().CPlusPlusModules)
    if (auto Target = namedModuleTarget(AST, TouchedIdentifier))
      return {std::move(*Target)};
  ASTNodeKind NodeKind;
  auto ASTResults = locateASTReferent(*CurLoc, TouchedIdentifier, AST,
                                      MainFilePath, Index, NodeKind);

  if (TouchedIdentifier && AST.getLangOpts().MSVCCompat && systemHeader(AST)) {
    // An attribute's owner need not carry its spelling. Looking up the
    // attribute name can replace that owner with an unrelated type.
    if (!ASTResults.empty() &&
        ASTNodeKind::getFromNodeKind<Attr>().isBaseOf(NodeKind))
      return ASTResults;
    const auto *T = TouchedIdentifier;
    auto Spelled = AST.getTokens().spelledTokens(SM.getMainFileID());
    if (T - Spelled.begin() >= 2 && T[-1].kind() == tok::coloncolon) {
      if (T[-2].kind() == tok::greater || T[-2].kind() == tok::greatergreater) {
        if (auto Positive = assertedTrait(AST, *T); !Positive.empty())
          return Positive;
      } else if (T[-2].kind() == tok::identifier && T + 1 != Spelled.end() &&
                 T[1].kind() == tok::l_paren) {
        // An unconstrained T::f inside a forwarding f is not a recursive call.
        auto Begin = SM.getFileOffset(T->location());
        auto Sel = SelectionTree::createRight(
            AST.getASTContext(), AST.getTokens(), Begin, Begin + T->length());
        auto *Node = Sel.commonAncestor();
        if (auto *Ref = Node ? Node->ASTNode.get<DependentScopeDeclRefExpr>()
                             : nullptr) {
          auto Q = Ref->getQualifier();
          if (Q.getKind() == NestedNameSpecifier::Kind::Type &&
              Q.getAsType()->getAs<TemplateTypeParmType>()) {
            for (auto *P = Node->Parent; P; P = P->Parent)
              if (auto *F = P->ASTNode.get<FunctionDecl>()) {
                auto *Method = dyn_cast<CXXMethodDecl>(F);
                if (Method && Method->isStatic() &&
                    F->getDeclName() == Ref->getDeclName() &&
                    !F->getDescribedFunctionTemplate())
                  return {};
                break;
              }
          }
        }
      }
    }
    if (T - Spelled.begin() >= 4 && T[-1].kind() == tok::coloncolon &&
        T[-3].kind() == tok::equal && T[-4].text(SM) == T->text(SM))
      if (auto Exact = exactSDKReference(AST, *T); !Exact.empty())
        return Exact;
    if (!ASTResults.empty() &&
        llvm::none_of(ASTResults, [&](const LocatedSymbol &S) {
          return StringRef(S.Name).split('<').first == T->text(SM);
        }))
      if (auto Exact = exactSDKReference(AST, *T); !Exact.empty())
        return Exact;
  }
  // Empty selections between '::' and a dependent type may resolve to
  // the previous qualifier. Don't jump to the wrong token in that case.
  if (!ASTResults.empty() && TouchedIdentifier &&
      *CurLoc == TouchedIdentifier->location() &&
      AST.getLangOpts().MSVCCompat) {
    auto Tokens = AST.getTokens().spelledTokens(SM.getMainFileID());
    if (TouchedIdentifier - Tokens.begin() >= 2 &&
        TouchedIdentifier[-1].kind() == tok::coloncolon && systemHeader(AST)) {
      auto Prev = TouchedIdentifier[-2].kind();
      if (llvm::all_of(ASTResults, [&](const LocatedSymbol &S) {
            auto Label = StringRef(S.Name).split('<').first;
            return Label != TouchedIdentifier->text(SM) &&
                   (Prev == tok::greater || Prev == tok::greatergreater ||
                    (Prev == tok::identifier &&
                     Label == TouchedIdentifier[-2].text(SM)));
          }))
        ASTResults.clear();
    }
  }
  if (!ASTResults.empty()) {
    // An implicitly created compiler builtin can have its first *use* as
    // its location. A declaration in the SDK, when one exists, has already
    // been looked up by builtin ID. Don't send F12 back to the same use.
    if (TouchedIdentifier && AST.getLangOpts().MSVCCompat &&
        TouchedIdentifier->text(SM).starts_with("__builtin_") &&
        AST.getPreprocessor()
            .getIdentifierInfo(TouchedIdentifier->text(SM))
            ->getBuiltinID() &&
        systemHeader(AST))
      llvm::erase_if(ASTResults, [&](const LocatedSymbol &S) {
        const auto &L = S.PreferredDeclaration;
        return L.uri.file().equals_insensitive(MainFilePath) &&
               L.range.contains(Pos) && (!S.Definition || *S.Definition == L);
      });
    return ASTResults;
  }

  if (TouchedIdentifier && !Index && !systemHeader(AST))
    if (auto Found = explicitTypeOrEnumerator(AST, TouchedIdentifier);
        !Found.empty())
      return Found;

  if (TouchedIdentifier && isDependentName(NodeKind) && !systemHeader(AST) &&
      needsConcreteReceiver(AST, *TouchedIdentifier))
    return {};

  // If the cursor can't be resolved directly, try fallback strategies.
  auto Word =
      SpelledWord::touching(*CurLoc, AST.getTokens(), AST.getLangOpts());
  if (Word) {
    bool Discarded = isDiscardedArgument(*Word, AST);
    // Stringizing, pasting or dropping an argument can leave no identifier
    // in the expanded program. A namesake in the project is not a reference.
    if (Discarded && !systemHeader(AST))
      return {};
    if (Discarded && Word->LikelyIdentifier && systemHeader(AST))
      if (auto Found = lexicalSDKName(AST, *Word); !Found.empty())
        return Found;
    if (TouchedIdentifier && !Word->ExpandedToken && systemHeader(AST))
      if (auto Macro = lateMacroInBody(AST, *TouchedIdentifier))
        return {std::move(*Macro)};
    if (Discarded ||
        (Word->ExpandedToken && Word->LikelyIdentifier && Word->SpelledToken &&
         Word->SpelledToken->kind() == tok::identifier &&
         Word->Text.starts_with("_") && systemHeader(AST))) {
      if (auto *Param = enclosingParameter(AST, *Word))
        return navigationCandidates(AST, {Param});
    }
    // At the left edge of an identifier the empty selection can also select
    // the preceding qualifier. Retry on the actual token before index lookup.
    if (Word->ExpandedToken && Word->LikelyIdentifier &&
        Word->Text.size() > 1 && *CurLoc == Word->Location) {
      auto Inner =
          locateASTReferent(CurLoc->getLocWithOffset(1), Word->SpelledToken,
                            AST, MainFilePath, Index, NodeKind);
      if (!Inner.empty() && llvm::all_of(Inner, [&](const LocatedSymbol &S) {
            return S.Name == Word->Text;
          }))
        return Inner;
    }
    // Is the same word nearby a real identifier that might refer to something?
    if (const syntax::Token *NearbyIdent =
            Discarded ? nullptr
                      : findNearbyIdentifier(*Word, AST.getTokens())) {
      if (auto Macro = locateMacroReferent(*NearbyIdent, AST, MainFilePath)) {
        log("Found macro definition heuristically using nearby identifier {0}",
            Word->Text);
        return {*std::move(Macro)};
      }
      ASTResults = locateASTReferent(NearbyIdent->location(), NearbyIdent, AST,
                                     MainFilePath, Index, NodeKind);
      if (!ASTResults.empty()) {
        log("Found definition heuristically using nearby identifier {0}",
            NearbyIdent->text(SM));
        return ASTResults;
      }
      vlog("No definition found using nearby identifier {0} at {1}", Word->Text,
           Word->Location.printToString(SM));
    }
    // No nearby word, or it didn't refer to anything either. Try the index.
    auto Members = visibleMemberCandidates(AST, *Word, Discarded, Index);
    if (!Members.empty())
      return Members;
    // The SDK may erase an argument entirely or use only its stringized
    // spelling. Unrelated same-name symbols in a partially loaded index
    // must not turn this into a jump. Lexical recovery ran above.
    if (Discarded && systemHeader(AST)) {
      auto Spelled = AST.getTokens().spelledTokens(SM.getMainFileID());
      auto *Tok = Word->SpelledToken;
      bool Qualified =
          (Tok != Spelled.begin() &&
           (Tok[-1].kind() == tok::coloncolon ||
            Tok[-1].kind() == tok::period || Tok[-1].kind() == tok::arrow)) ||
          (Tok + 1 != Spelled.end() && Tok[1].kind() == tok::coloncolon);
      // A CRT deprecation annotation names an alternative public API.
      // Require a function in the SDK, never a same-name project symbol.
      if (!Qualified && Tok != Spelled.begin() && Tok - Spelled.begin() >= 2 &&
          Tok[-1].kind() == tok::l_paren &&
          Tok[-2].text(SM).ends_with("_DEPRECATE") && Index) {
        FuzzyFindRequest Req;
        Req.Query = Word->Text.str();
        Req.Scopes = {""};
        auto &FM = SM.getFileManager();
        auto Dir = FM.getOptionalDirectoryRef(
            llvm::sys::path::parent_path(MainFilePath));
        std::vector<LocatedSymbol> APIs;
        bool Partial = Index->fuzzyFind(Req, [&](const Symbol &Sym) {
          if (Sym.Name != Word->Text ||
              Sym.SymInfo.Kind != index::SymbolKind::Function)
            return;
          if (auto L = toLSPLocation(Sym.CanonicalDeclaration, MainFilePath))
            if (Dir && FM.getOptionalDirectoryRef(
                           llvm::sys::path::parent_path(L->uri.file())) == Dir)
              APIs.push_back({Req.Query, *L, std::nullopt, Sym.ID});
        });
        if (!Partial && APIs.size() == 1)
          return APIs;
      }
      if (!Qualified)
        return {};
    }
    auto TextualResults =
        locateSymbolTextually(*Word, AST, Index, MainFilePath, NodeKind);
    if (!TextualResults.empty())
      return TextualResults;
  }

  return {};
}

std::vector<DocumentLink> getDocumentLinks(ParsedAST &AST) {
  const auto &SM = AST.getSourceManager();

  std::vector<DocumentLink> Result;
  for (auto &Inc : AST.getIncludeStructure().MainFileIncludes) {
    if (Inc.Resolved.empty())
      continue;

    // Get the location of the # symbole of the "#include ..." statement
    auto HashLoc = SM.getComposedLoc(SM.getMainFileID(), Inc.HashOffset);

    // get the # Token itself, std::next to get the "include" token and the
    // first token after (aka "File Token")
    const auto *HashTok = AST.getTokens().spelledTokenContaining(HashLoc);
    assert(HashTok && "got inclusion at wrong offset");
    const auto *IncludeTok = std::next(HashTok);
    const auto *FileTok = std::next(IncludeTok);

    // The File Token can either be of kind :
    // "less" if using the "#include <h-char-sequence> new-line" syntax
    // "string_literal" if using the "#include "q-char-sequence" new-line"
    // syntax something else (most likely "identifier") if using the "#include
    // pp-tokens new-line" syntax (#include with macro argument)

    CharSourceRange FileRange;

    if (FileTok->kind() == tok::TokenKind::less) {
      // FileTok->range would only include the '<' char. Hence we explicitly use
      // Inc.Written's length.
      FileRange =
          syntax::FileRange(SM, FileTok->location(), Inc.Written.length())
              .toCharRange(SM);
    } else if (FileTok->kind() == tok::TokenKind::string_literal) {
      // FileTok->range includes the quotes for string literals so just return
      // it.
      FileRange = FileTok->range(SM).toCharRange(SM);
    } else {
      // FileTok is the first Token of a macro spelling

      // Report the range of the first token (as it should be the macro
      // identifier)
      // We could use the AST to find the last spelled token of the macro and
      // report a range spanning the full macro expression, but it would require
      // using token-buffers that are deemed too unstable and crash-prone
      // due to optimizations in cland

      FileRange = FileTok->range(SM).toCharRange(SM);
    }

    Result.push_back(
        DocumentLink({halfOpenToRange(SM, FileRange),
                      URIForFile::canonicalize(Inc.Resolved, AST.tuPath())}));
  }

  return Result;
}

namespace {

/// Collects references to symbols within the main file.
class ReferenceFinder : public index::IndexDataConsumer {
public:
  struct Reference {
    syntax::Token SpelledTok;
    index::SymbolRoleSet Role;
    const Decl *Container;

    Range range(const SourceManager &SM) const {
      return halfOpenToRange(SM, SpelledTok.range(SM).toCharRange(SM));
    }
  };

  ReferenceFinder(ParsedAST &AST,
                  const llvm::ArrayRef<const NamedDecl *> Targets,
                  bool PerToken)
      : PerToken(PerToken), AST(AST) {
    for (const NamedDecl *ND : Targets) {
      TargetDecls.insert(ND->getCanonicalDecl());
      if (auto *Constructor = llvm::dyn_cast<clang::CXXConstructorDecl>(ND))
        TargetConstructors.insert(Constructor);
    }
  }

  std::vector<Reference> take() && {
    llvm::sort(References, [](const Reference &L, const Reference &R) {
      auto LTok = L.SpelledTok.location();
      auto RTok = R.SpelledTok.location();
      return std::tie(LTok, L.Role) < std::tie(RTok, R.Role);
    });
    // We sometimes see duplicates when parts of the AST get traversed twice.
    References.erase(llvm::unique(References,
                                  [](const Reference &L, const Reference &R) {
                                    auto LTok = L.SpelledTok.location();
                                    auto RTok = R.SpelledTok.location();
                                    return std::tie(LTok, L.Role) ==
                                           std::tie(RTok, R.Role);
                                  }),
                     References.end());
    return std::move(References);
  }

  bool forwardsToConstructor(const Decl *D) {
    if (TargetConstructors.empty())
      return false;
    const auto *FD = llvm::dyn_cast<clang::FunctionDecl>(D);
    if (!FD)
      return false;
    for (const auto *Ctor :
         getForwardedConstructors(FD, AST.ForwardingToConstructorCache))
      if (TargetConstructors.contains(Ctor))
        return true;
    return false;
  }

  bool
  handleDeclOccurrence(const Decl *D, index::SymbolRoleSet Roles,
                       llvm::ArrayRef<index::SymbolRelation> Relations,
                       SourceLocation Loc,
                       index::IndexDataConsumer::ASTNodeInfo ASTNode) override {
    if (!TargetDecls.contains(D->getCanonicalDecl()) &&
        !forwardsToConstructor(ASTNode.OrigD))
      return true;
    const SourceManager &SM = AST.getSourceManager();
    if (!isInsideMainFile(Loc, SM))
      return true;
    const auto &TB = AST.getTokens();

    llvm::SmallVector<SourceLocation, 1> Locs;
    if (PerToken) {
      // Check whether this is one of the few constructs where the reference
      // can be split over several tokens.
      if (auto *OME = llvm::dyn_cast_or_null<ObjCMessageExpr>(ASTNode.OrigE)) {
        OME->getSelectorLocs(Locs);
      } else if (auto *OMD =
                     llvm::dyn_cast_or_null<ObjCMethodDecl>(ASTNode.OrigD)) {
        OMD->getSelectorLocs(Locs);
      }
      // Sanity check: we expect the *first* token to match the reported loc.
      // Otherwise, maybe it was e.g. some other kind of reference to a Decl.
      if (!Locs.empty() && Locs.front() != Loc)
        Locs.clear(); // First token doesn't match, assume our guess was wrong.
    }
    if (Locs.empty())
      Locs.push_back(Loc);

    SymbolCollector::Options CollectorOpts;
    CollectorOpts.CollectMainFileSymbols = true;
    for (SourceLocation L : Locs) {
      L = SM.getFileLoc(L);
      if (const auto *Tok = TB.spelledTokenContaining(L))
        References.push_back(
            {*Tok, Roles,
             SymbolCollector::getRefContainer(ASTNode.Parent, CollectorOpts)});
    }
    return true;
  }

private:
  bool PerToken; // If true, report 3 references for split ObjC selector names.
  std::vector<Reference> References;
  ParsedAST &AST;
  llvm::DenseSet<const Decl *> TargetDecls;
  // Constructors need special handling since they can be hidden behind forwards
  llvm::DenseSet<const CXXConstructorDecl *> TargetConstructors;
};

std::vector<ReferenceFinder::Reference>
findRefs(const llvm::ArrayRef<const NamedDecl *> TargetDecls, ParsedAST &AST,
         bool PerToken) {
  ReferenceFinder RefFinder(AST, TargetDecls, PerToken);
  index::IndexingOptions IndexOpts;
  IndexOpts.SystemSymbolFilter =
      index::IndexingOptions::SystemSymbolFilterKind::All;
  IndexOpts.IndexFunctionLocals = true;
  IndexOpts.IndexParametersInDeclarations = true;
  IndexOpts.IndexTemplateParameters = true;
  indexTopLevelDecls(AST.getASTContext(), AST.getPreprocessor(),
                     AST.getLocalTopLevelDecls(), RefFinder, IndexOpts);
  return std::move(RefFinder).take();
}

const Stmt *getFunctionBody(DynTypedNode N) {
  if (const auto *FD = N.get<FunctionDecl>())
    return FD->getBody();
  if (const auto *FD = N.get<BlockDecl>())
    return FD->getBody();
  if (const auto *FD = N.get<LambdaExpr>())
    return FD->getBody();
  if (const auto *FD = N.get<ObjCMethodDecl>())
    return FD->getBody();
  return nullptr;
}

const Stmt *getLoopBody(DynTypedNode N) {
  if (const auto *LS = N.get<ForStmt>())
    return LS->getBody();
  if (const auto *LS = N.get<CXXForRangeStmt>())
    return LS->getBody();
  if (const auto *LS = N.get<WhileStmt>())
    return LS->getBody();
  if (const auto *LS = N.get<DoStmt>())
    return LS->getBody();
  return nullptr;
}

// AST traversal to highlight control flow statements under some root.
// Once we hit further control flow we prune the tree (or at least restrict
// what we highlight) so we capture e.g. breaks from the outer loop only.
class FindControlFlow : public RecursiveASTVisitor<FindControlFlow> {
  // Types of control-flow statements we might highlight.
  enum Target {
    Break = 1,
    Continue = 2,
    Return = 4,
    Case = 8,
    Throw = 16,
    Goto = 32,
    All = Break | Continue | Return | Case | Throw | Goto,
  };
  int Ignore = 0;     // bitmask of Target - what are we *not* highlighting?
  SourceRange Bounds; // Half-open, restricts reported targets.
  std::vector<SourceLocation> &Result;
  const SourceManager &SM;

  // Masks out targets for a traversal into D.
  // Traverses the subtree using Delegate() if any targets remain.
  template <typename Func>
  bool filterAndTraverse(DynTypedNode D, const Func &Delegate) {
    llvm::scope_exit RestoreIgnore(
        [OldIgnore(Ignore), this] { Ignore = OldIgnore; });
    if (getFunctionBody(D))
      Ignore = All;
    else if (getLoopBody(D))
      Ignore |= Continue | Break;
    else if (D.get<SwitchStmt>())
      Ignore |= Break | Case;
    // Prune tree if we're not looking for anything.
    return (Ignore == All) ? true : Delegate();
  }

  void found(Target T, SourceLocation Loc) {
    if (T & Ignore)
      return;
    if (SM.isBeforeInTranslationUnit(Loc, Bounds.getBegin()) ||
        SM.isBeforeInTranslationUnit(Bounds.getEnd(), Loc))
      return;
    Result.push_back(Loc);
  }

public:
  FindControlFlow(SourceRange Bounds, std::vector<SourceLocation> &Result,
                  const SourceManager &SM)
      : Bounds(Bounds), Result(Result), SM(SM) {}

  // When traversing function or loops, limit targets to those that still
  // refer to the original root.
  bool TraverseDecl(Decl *D) {
    return !D || filterAndTraverse(DynTypedNode::create(*D), [&] {
      return RecursiveASTVisitor::TraverseDecl(D);
    });
  }
  bool TraverseStmt(Stmt *S) {
    return !S || filterAndTraverse(DynTypedNode::create(*S), [&] {
      return RecursiveASTVisitor::TraverseStmt(S);
    });
  }

  // Add leaves that we found and want.
  bool VisitReturnStmt(ReturnStmt *R) {
    found(Return, R->getReturnLoc());
    return true;
  }
  bool VisitBreakStmt(BreakStmt *B) {
    found(Break, B->getKwLoc());
    return true;
  }
  bool VisitContinueStmt(ContinueStmt *C) {
    found(Continue, C->getKwLoc());
    return true;
  }
  bool VisitSwitchCase(SwitchCase *C) {
    found(Case, C->getKeywordLoc());
    return true;
  }
  bool VisitCXXThrowExpr(CXXThrowExpr *T) {
    found(Throw, T->getThrowLoc());
    return true;
  }
  bool VisitGotoStmt(GotoStmt *G) {
    // Goto is interesting if its target is outside the root.
    if (const auto *LD = G->getLabel()) {
      if (SM.isBeforeInTranslationUnit(LD->getLocation(), Bounds.getBegin()) ||
          SM.isBeforeInTranslationUnit(Bounds.getEnd(), LD->getLocation()))
        found(Goto, G->getGotoLoc());
    }
    return true;
  }
};

// Given a location within a switch statement, return the half-open range that
// covers the case it's contained in.
// We treat `case X: case Y: ...` as one case, and assume no other fallthrough.
SourceRange findCaseBounds(const SwitchStmt &Switch, SourceLocation Loc,
                           const SourceManager &SM) {
  // Cases are not stored in order, sort them first.
  // (In fact they seem to be stored in reverse order, don't rely on this)
  std::vector<const SwitchCase *> Cases;
  for (const SwitchCase *Case = Switch.getSwitchCaseList(); Case;
       Case = Case->getNextSwitchCase())
    Cases.push_back(Case);
  llvm::sort(Cases, [&](const SwitchCase *L, const SwitchCase *R) {
    return SM.isBeforeInTranslationUnit(L->getKeywordLoc(), R->getKeywordLoc());
  });

  // Find the first case after the target location, the end of our range.
  auto CaseAfter = llvm::partition_point(Cases, [&](const SwitchCase *C) {
    return !SM.isBeforeInTranslationUnit(Loc, C->getKeywordLoc());
  });
  SourceLocation End = CaseAfter == Cases.end() ? Switch.getEndLoc()
                                                : (*CaseAfter)->getKeywordLoc();

  // Our target can be before the first case - cases are optional!
  if (CaseAfter == Cases.begin())
    return SourceRange(Switch.getBeginLoc(), End);
  // The start of our range is usually the previous case, but...
  auto CaseBefore = std::prev(CaseAfter);
  // ... rewind CaseBefore to the first in a `case A: case B: ...` sequence.
  while (CaseBefore != Cases.begin() &&
         (*std::prev(CaseBefore))->getSubStmt() == *CaseBefore)
    --CaseBefore;
  return SourceRange((*CaseBefore)->getKeywordLoc(), End);
}

// Returns the locations of control flow statements related to N. e.g.:
//   for    => branches: break/continue/return/throw
//   break  => controlling loop (forwhile/do), and its related control flow
//   return => all returns/throws from the same function
// When an inner block is selected, we include branches bound to outer blocks
// as these are exits from the inner block. e.g. return in a for loop.
// FIXME: We don't analyze catch blocks, throw is treated the same as return.
std::vector<SourceLocation> relatedControlFlow(const SelectionTree::Node &N) {
  const SourceManager &SM =
      N.getDeclContext().getParentASTContext().getSourceManager();
  std::vector<SourceLocation> Result;

  // First, check if we're at a node that can resolve to a root.
  enum class Cur { None, Break, Continue, Return, Case, Throw } Cursor;
  if (N.ASTNode.get<BreakStmt>()) {
    Cursor = Cur::Break;
  } else if (N.ASTNode.get<ContinueStmt>()) {
    Cursor = Cur::Continue;
  } else if (N.ASTNode.get<ReturnStmt>()) {
    Cursor = Cur::Return;
  } else if (N.ASTNode.get<CXXThrowExpr>()) {
    Cursor = Cur::Throw;
  } else if (N.ASTNode.get<SwitchCase>()) {
    Cursor = Cur::Case;
  } else if (const GotoStmt *GS = N.ASTNode.get<GotoStmt>()) {
    // We don't know what root to associate with, but highlight the goto/label.
    Result.push_back(GS->getGotoLoc());
    if (const auto *LD = GS->getLabel())
      Result.push_back(LD->getLocation());
    Cursor = Cur::None;
  } else {
    Cursor = Cur::None;
  }

  const Stmt *Root = nullptr; // Loop or function body to traverse.
  SourceRange Bounds;
  // Look up the tree for a root (or just at this node if we didn't find a leaf)
  for (const auto *P = &N; P; P = P->Parent) {
    // return associates with enclosing function
    if (const Stmt *FunctionBody = getFunctionBody(P->ASTNode)) {
      if (Cursor == Cur::Return || Cursor == Cur::Throw) {
        Root = FunctionBody;
      }
      break; // other leaves don't cross functions.
    }
    // break/continue associate with enclosing loop.
    if (const Stmt *LoopBody = getLoopBody(P->ASTNode)) {
      if (Cursor == Cur::None || Cursor == Cur::Break ||
          Cursor == Cur::Continue) {
        Root = LoopBody;
        // Highlight the loop keyword itself.
        // FIXME: for do-while, this only covers the `do`..
        Result.push_back(P->ASTNode.getSourceRange().getBegin());
        break;
      }
    }
    // For switches, users think of case statements as control flow blocks.
    // We highlight only occurrences surrounded by the same case.
    // We don't detect fallthrough (other than 'case X, case Y').
    if (const auto *SS = P->ASTNode.get<SwitchStmt>()) {
      if (Cursor == Cur::Break || Cursor == Cur::Case) {
        Result.push_back(SS->getSwitchLoc()); // Highlight the switch.
        Root = SS->getBody();
        // Limit to enclosing case, if there is one.
        Bounds = findCaseBounds(*SS, N.ASTNode.getSourceRange().getBegin(), SM);
        break;
      }
    }
    // If we didn't start at some interesting node, we're done.
    if (Cursor == Cur::None)
      break;
  }
  if (Root) {
    if (!Bounds.isValid())
      Bounds = Root->getSourceRange();
    FindControlFlow(Bounds, Result, SM).TraverseStmt(const_cast<Stmt *>(Root));
  }
  return Result;
}

DocumentHighlight toHighlight(const ReferenceFinder::Reference &Ref,
                              const SourceManager &SM) {
  DocumentHighlight DH;
  DH.range = Ref.range(SM);
  if (Ref.Role & index::SymbolRoleSet(index::SymbolRole::Write))
    DH.kind = DocumentHighlightKind::Write;
  else if (Ref.Role & index::SymbolRoleSet(index::SymbolRole::Read))
    DH.kind = DocumentHighlightKind::Read;
  else
    DH.kind = DocumentHighlightKind::Text;
  return DH;
}

std::optional<DocumentHighlight> toHighlight(SourceLocation Loc,
                                             const syntax::TokenBuffer &TB) {
  Loc = TB.sourceManager().getFileLoc(Loc);
  if (const auto *Tok = TB.spelledTokenContaining(Loc)) {
    DocumentHighlight Result;
    Result.range = halfOpenToRange(
        TB.sourceManager(),
        CharSourceRange::getCharRange(Tok->location(), Tok->endLocation()));
    return Result;
  }
  return std::nullopt;
}

} // namespace

std::vector<DocumentHighlight> findDocumentHighlights(ParsedAST &AST,
                                                      Position Pos) {
  const SourceManager &SM = AST.getSourceManager();
  // FIXME: show references to macro within file?
  auto CurLoc = sourceLocationInMainFile(SM, Pos);
  if (!CurLoc) {
    llvm::consumeError(CurLoc.takeError());
    return {};
  }
  std::vector<DocumentHighlight> Result;
  auto TryTree = [&](SelectionTree ST) {
    if (const SelectionTree::Node *N = ST.commonAncestor()) {
      DeclRelationSet Relations =
          DeclRelation::TemplatePattern | DeclRelation::Alias;
      auto TargetDecls =
          targetDecl(N->ASTNode, Relations, AST.getHeuristicResolver());
      if (!TargetDecls.empty()) {
        // FIXME: we may get multiple DocumentHighlights with the same location
        // and different kinds, deduplicate them.
        for (const auto &Ref : findRefs(TargetDecls, AST, /*PerToken=*/true))
          Result.push_back(toHighlight(Ref, SM));
        return true;
      }
      auto ControlFlow = relatedControlFlow(*N);
      if (!ControlFlow.empty()) {
        for (SourceLocation Loc : ControlFlow)
          if (auto Highlight = toHighlight(Loc, AST.getTokens()))
            Result.push_back(std::move(*Highlight));
        return true;
      }
    }
    return false;
  };

  unsigned Offset =
      AST.getSourceManager().getDecomposedSpellingLoc(*CurLoc).second;
  SelectionTree::createEach(AST.getASTContext(), AST.getTokens(), Offset,
                            Offset, TryTree);
  return Result;
}

std::vector<LocatedSymbol> findImplementations(ParsedAST &AST, Position Pos,
                                               const SymbolIndex *Index) {
  // We rely on index to find the implementations in subclasses.
  // FIXME: Index can be stale, so we may loose some latest results from the
  // main file.
  if (!Index)
    return {};
  const SourceManager &SM = AST.getSourceManager();
  auto CurLoc = sourceLocationInMainFile(SM, Pos);
  if (!CurLoc) {
    elog("Failed to convert position to source location: {0}",
         CurLoc.takeError());
    return {};
  }
  DeclRelationSet Relations =
      DeclRelation::TemplatePattern | DeclRelation::Alias;
  llvm::DenseSet<SymbolID> IDs;
  RelationKind QueryKind = RelationKind::OverriddenBy;
  for (const NamedDecl *ND : getDeclAtPosition(AST, *CurLoc, Relations)) {
    if (const auto *CXXMD = llvm::dyn_cast<CXXMethodDecl>(ND)) {
      if (CXXMD->isVirtual()) {
        IDs.insert(getSymbolID(ND));
        QueryKind = RelationKind::OverriddenBy;
      }
    } else if (const auto *RD = dyn_cast<CXXRecordDecl>(ND)) {
      IDs.insert(getSymbolID(RD));
      QueryKind = RelationKind::BaseOf;
    } else if (const auto *OMD = dyn_cast<ObjCMethodDecl>(ND)) {
      IDs.insert(getSymbolID(OMD));
      QueryKind = RelationKind::OverriddenBy;
    } else if (const auto *ID = dyn_cast<ObjCInterfaceDecl>(ND)) {
      IDs.insert(getSymbolID(ID));
      QueryKind = RelationKind::BaseOf;
    }
  }
  return findImplementors(std::move(IDs), QueryKind, Index, AST.tuPath());
}

namespace {
// Recursively finds all the overridden methods of `CMD` in complete type
// hierarchy.
void getOverriddenMethods(const CXXMethodDecl *CMD,
                          llvm::DenseSet<SymbolID> &OverriddenMethods) {
  if (!CMD)
    return;
  for (const CXXMethodDecl *Base : CMD->overridden_methods()) {
    if (auto ID = getSymbolID(Base))
      OverriddenMethods.insert(ID);
    getOverriddenMethods(Base, OverriddenMethods);
  }
}

// Recursively finds all the overridden methods of `OMD` in complete type
// hierarchy.
void getOverriddenMethods(const ObjCMethodDecl *OMD,
                          llvm::DenseSet<SymbolID> &OverriddenMethods) {
  if (!OMD)
    return;
  llvm::SmallVector<const ObjCMethodDecl *, 4> Overrides;
  OMD->getOverriddenMethods(Overrides);
  for (const ObjCMethodDecl *Base : Overrides) {
    if (auto ID = getSymbolID(Base))
      OverriddenMethods.insert(ID);
    getOverriddenMethods(Base, OverriddenMethods);
  }
}

std::optional<std::string>
stringifyContainerForMainFileRef(const Decl *Container) {
  // FIXME We might also want to display the signature here
  // When doing so, remember to also add the Signature to index results!
  if (auto *ND = llvm::dyn_cast_if_present<NamedDecl>(Container))
    return printQualifiedName(*ND);
  return {};
}

std::optional<ReferencesResult>
maybeFindIncludeReferences(ParsedAST &AST, Position Pos,
                           URIForFile URIMainFile) {
  const auto &Includes = AST.getIncludeStructure().MainFileIncludes;
  auto IncludeOnLine = llvm::find_if(Includes, [&Pos](const Inclusion &Inc) {
    return Inc.HashLine == Pos.line;
  });
  if (IncludeOnLine == Includes.end())
    return std::nullopt;

  const SourceManager &SM = AST.getSourceManager();
  ReferencesResult Results;
  auto Converted = convertIncludes(AST);
  include_cleaner::walkUsed(
      AST.getLocalTopLevelDecls(), collectMacroReferences(AST),
      &AST.getPragmaIncludes(), AST.getPreprocessor(),
      [&](const include_cleaner::SymbolReference &Ref,
          llvm::ArrayRef<include_cleaner::Header> Providers) {
        if (Ref.RT != include_cleaner::RefType::Explicit ||
            !isPreferredProvider(*IncludeOnLine, Converted, Providers))
          return;

        auto Loc = SM.getFileLoc(Ref.RefLocation);
        // File locations can be outside of the main file if macro is
        // expanded through an #include.
        while (SM.getFileID(Loc) != SM.getMainFileID())
          Loc = SM.getIncludeLoc(SM.getFileID(Loc));

        ReferencesResult::Reference Result;
        const auto *Token = AST.getTokens().spelledTokenContaining(Loc);
        assert(Token && "references expected token here");
        Result.Loc.range = Range{sourceLocToPosition(SM, Token->location()),
                                 sourceLocToPosition(SM, Token->endLocation())};
        Result.Loc.uri = URIMainFile;
        Results.References.push_back(std::move(Result));
      });
  if (Results.References.empty())
    return std::nullopt;

  // Add the #include line to the references list.
  ReferencesResult::Reference Result;
  Result.Loc.range = rangeTillEOL(SM.getBufferData(SM.getMainFileID()),
                                  IncludeOnLine->HashOffset);
  Result.Loc.uri = std::move(URIMainFile);
  Results.References.push_back(std::move(Result));
  return Results;
}
} // namespace

ReferencesResult findReferences(ParsedAST &AST, Position Pos, uint32_t Limit,
                                const SymbolIndex *Index, bool AddContext) {
  ReferencesResult Results;
  const SourceManager &SM = AST.getSourceManager();
  auto MainFilePath = AST.tuPath();
  auto URIMainFile = URIForFile::canonicalize(MainFilePath, MainFilePath);
  auto CurLoc = sourceLocationInMainFile(SM, Pos);
  if (!CurLoc) {
    llvm::consumeError(CurLoc.takeError());
    return {};
  }

  const auto IncludeReferences =
      maybeFindIncludeReferences(AST, Pos, URIMainFile);
  if (IncludeReferences)
    return *IncludeReferences;

  llvm::DenseSet<SymbolID> IDsToQuery, OverriddenMethods;

  const auto *IdentifierAtCursor =
      syntax::spelledIdentifierTouching(*CurLoc, AST.getTokens());
  std::optional<DefinedMacro> Macro;
  if (IdentifierAtCursor)
    Macro = locateMacroAt(*IdentifierAtCursor, AST.getPreprocessor());
  if (Macro) {
    // Handle references to macro.
    if (auto MacroSID = getSymbolID(Macro->Name, Macro->Info, SM)) {
      // Collect macro references from main file.
      const auto &IDToRefs = AST.getMacros().MacroRefs;
      auto Refs = IDToRefs.find(MacroSID);
      if (Refs != IDToRefs.end()) {
        for (const auto &Ref : Refs->second) {
          ReferencesResult::Reference Result;
          Result.Loc.range = Ref.toRange(SM);
          Result.Loc.uri = URIMainFile;
          if (Ref.IsDefinition) {
            Result.Attributes |= ReferencesResult::Declaration;
            Result.Attributes |= ReferencesResult::Definition;
          }
          Results.References.push_back(std::move(Result));
        }
      }
      IDsToQuery.insert(MacroSID);
    }
  } else {
    // Handle references to Decls.

    DeclRelationSet Relations =
        DeclRelation::TemplatePattern | DeclRelation::Alias;
    std::vector<const NamedDecl *> Decls =
        getDeclAtPosition(AST, *CurLoc, Relations);
    llvm::SmallVector<const NamedDecl *> TargetsInMainFile;
    for (const NamedDecl *D : Decls) {
      auto ID = getSymbolID(D);
      if (!ID)
        continue;
      TargetsInMainFile.push_back(D);
      // Not all symbols can be referenced from outside (e.g. function-locals).
      // TODO: we could skip TU-scoped symbols here (e.g. static functions) if
      // we know this file isn't a header. The details might be tricky.
      if (D->getParentFunctionOrMethod())
        continue;
      IDsToQuery.insert(ID);
    }

    RelationsRequest OverriddenBy;
    if (Index) {
      OverriddenBy.Predicate = RelationKind::OverriddenBy;
      for (const NamedDecl *ND : Decls) {
        // Special case: For virtual methods, report decl/def of overrides and
        // references to all overridden methods in complete type hierarchy.
        if (const auto *CMD = llvm::dyn_cast<CXXMethodDecl>(ND)) {
          if (CMD->isVirtual()) {
            if (auto ID = getSymbolID(CMD))
              OverriddenBy.Subjects.insert(ID);
            getOverriddenMethods(CMD, OverriddenMethods);
          }
        }
        // Special case: Objective-C methods can override a parent class or
        // protocol, we should be sure to report references to those.
        if (const auto *OMD = llvm::dyn_cast<ObjCMethodDecl>(ND)) {
          OverriddenBy.Subjects.insert(getSymbolID(OMD));
          getOverriddenMethods(OMD, OverriddenMethods);
        }
      }
    }

    // We traverse the AST to find references in the main file.
    auto MainFileRefs = findRefs(TargetsInMainFile, AST, /*PerToken=*/false);
    // We may get multiple refs with the same location and different Roles, as
    // cross-reference is only interested in locations, we deduplicate them
    // by the location to avoid emitting duplicated locations.
    MainFileRefs.erase(llvm::unique(MainFileRefs,
                                    [](const ReferenceFinder::Reference &L,
                                       const ReferenceFinder::Reference &R) {
                                      return L.SpelledTok.location() ==
                                             R.SpelledTok.location();
                                    }),
                       MainFileRefs.end());
    for (const auto &Ref : MainFileRefs) {
      ReferencesResult::Reference Result;
      Result.Loc.range = Ref.range(SM);
      Result.Loc.uri = URIMainFile;
      if (AddContext)
        Result.Loc.containerName =
            stringifyContainerForMainFileRef(Ref.Container);
      if (Ref.Role & static_cast<unsigned>(index::SymbolRole::Declaration))
        Result.Attributes |= ReferencesResult::Declaration;
      // clang-index doesn't report definitions as declarations, but they are.
      if (Ref.Role & static_cast<unsigned>(index::SymbolRole::Definition))
        Result.Attributes |=
            ReferencesResult::Definition | ReferencesResult::Declaration;
      Results.References.push_back(std::move(Result));
    }
    // Add decl/def of overridding methods.
    if (Index && !OverriddenBy.Subjects.empty()) {
      LookupRequest ContainerLookup;
      // Different overrides will always be contained in different classes, so
      // we have a one-to-one mapping between SymbolID and index here, thus we
      // don't need to use std::vector as the map's value type.
      llvm::DenseMap<SymbolID, size_t> RefIndexForContainer;
      Index->relations(OverriddenBy, [&](const SymbolID &Subject,
                                         const Symbol &Object) {
        if (Limit && Results.References.size() >= Limit) {
          Results.HasMore = true;
          return;
        }
        const auto LSPLocDecl =
            toLSPLocation(Object.CanonicalDeclaration, MainFilePath);
        const auto LSPLocDef = toLSPLocation(Object.Definition, MainFilePath);
        if (LSPLocDecl && LSPLocDecl != LSPLocDef) {
          ReferencesResult::Reference Result;
          Result.Loc = {std::move(*LSPLocDecl), std::nullopt};
          Result.Attributes =
              ReferencesResult::Declaration | ReferencesResult::Override;
          RefIndexForContainer.insert({Object.ID, Results.References.size()});
          ContainerLookup.IDs.insert(Object.ID);
          Results.References.push_back(std::move(Result));
        }
        if (LSPLocDef) {
          ReferencesResult::Reference Result;
          Result.Loc = {std::move(*LSPLocDef), std::nullopt};
          Result.Attributes = ReferencesResult::Declaration |
                              ReferencesResult::Definition |
                              ReferencesResult::Override;
          RefIndexForContainer.insert({Object.ID, Results.References.size()});
          ContainerLookup.IDs.insert(Object.ID);
          Results.References.push_back(std::move(Result));
        }
      });

      if (!ContainerLookup.IDs.empty() && AddContext)
        Index->lookup(ContainerLookup, [&](const Symbol &Container) {
          auto Ref = RefIndexForContainer.find(Container.ID);
          assert(Ref != RefIndexForContainer.end());
          Results.References[Ref->getSecond()].Loc.containerName =
              Container.Scope.str() + Container.Name.str();
        });
    }
  }
  // Now query the index for references from other files.
  auto QueryIndex = [&](llvm::DenseSet<SymbolID> IDs, bool AllowAttributes,
                        bool AllowMainFileSymbols) {
    if (IDs.empty() || !Index || Results.HasMore)
      return;
    RefsRequest Req;
    Req.IDs = std::move(IDs);
    if (Limit) {
      if (Limit < Results.References.size()) {
        // We've already filled our quota, still check the index to correctly
        // return the `HasMore` info.
        Req.Limit = 0;
      } else {
        // Query index only for the remaining size.
        Req.Limit = Limit - Results.References.size();
      }
    }
    LookupRequest ContainerLookup;
    llvm::DenseMap<SymbolID, std::vector<size_t>> RefIndicesForContainer;
    Results.HasMore |= Index->refs(Req, [&](const Ref &R) {
      auto LSPLoc = toLSPLocation(R.Location, MainFilePath);
      // Avoid indexed results for the main file - the AST is authoritative.
      if (!LSPLoc ||
          (!AllowMainFileSymbols && LSPLoc->uri.file() == MainFilePath))
        return;
      ReferencesResult::Reference Result;
      Result.Loc = {std::move(*LSPLoc), std::nullopt};
      if (AllowAttributes) {
        if ((R.Kind & RefKind::Declaration) == RefKind::Declaration)
          Result.Attributes |= ReferencesResult::Declaration;
        // FIXME: our index should definitely store def | decl separately!
        if ((R.Kind & RefKind::Definition) == RefKind::Definition)
          Result.Attributes |=
              ReferencesResult::Declaration | ReferencesResult::Definition;
      }
      if (AddContext) {
        SymbolID Container = R.Container;
        ContainerLookup.IDs.insert(Container);
        RefIndicesForContainer[Container].push_back(Results.References.size());
      }
      Results.References.push_back(std::move(Result));
    });

    if (!ContainerLookup.IDs.empty() && AddContext)
      Index->lookup(ContainerLookup, [&](const Symbol &Container) {
        auto Ref = RefIndicesForContainer.find(Container.ID);
        assert(Ref != RefIndicesForContainer.end());
        auto ContainerName = Container.Scope.str() + Container.Name.str();
        for (auto I : Ref->getSecond()) {
          Results.References[I].Loc.containerName = ContainerName;
        }
      });
  };
  QueryIndex(std::move(IDsToQuery), /*AllowAttributes=*/true,
             /*AllowMainFileSymbols=*/false);
  // For a virtual method: Occurrences of BaseMethod should be treated as refs
  // and not as decl/def. Allow symbols from main file since AST does not report
  // these.
  QueryIndex(std::move(OverriddenMethods), /*AllowAttributes=*/false,
             /*AllowMainFileSymbols=*/true);
  return Results;
}

std::vector<SymbolDetails> getSymbolInfo(ParsedAST &AST, Position Pos) {
  const SourceManager &SM = AST.getSourceManager();
  auto CurLoc = sourceLocationInMainFile(SM, Pos);
  if (!CurLoc) {
    llvm::consumeError(CurLoc.takeError());
    return {};
  }
  auto MainFilePath = AST.tuPath();
  std::vector<SymbolDetails> Results;

  // We also want the targets of using-decls, so we include
  // DeclRelation::Underlying.
  DeclRelationSet Relations = DeclRelation::TemplatePattern |
                              DeclRelation::Alias | DeclRelation::Underlying;
  for (const NamedDecl *D : getDeclAtPosition(AST, *CurLoc, Relations)) {
    D = getPreferredDecl(D);

    SymbolDetails NewSymbol;
    std::string QName = printQualifiedName(*D);
    auto SplitQName = splitQualifiedName(QName);
    NewSymbol.containerName = std::string(SplitQName.first);
    NewSymbol.name = std::string(SplitQName.second);

    if (NewSymbol.containerName.empty()) {
      if (const auto *ParentND =
              dyn_cast_or_null<NamedDecl>(D->getDeclContext()))
        NewSymbol.containerName = printQualifiedName(*ParentND);
    }
    llvm::SmallString<32> USR;
    if (!index::generateUSRForDecl(D, USR)) {
      NewSymbol.USR = std::string(USR);
      NewSymbol.ID = SymbolID(NewSymbol.USR);
    }
    if (const NamedDecl *Def = getDefinition(D))
      NewSymbol.definitionRange = makeLocation(
          AST.getASTContext(), nameLocation(*Def, SM), MainFilePath);
    NewSymbol.declarationRange =
        makeLocation(AST.getASTContext(), nameLocation(*D, SM), MainFilePath);

    Results.push_back(std::move(NewSymbol));
  }

  const auto *IdentifierAtCursor =
      syntax::spelledIdentifierTouching(*CurLoc, AST.getTokens());
  if (!IdentifierAtCursor)
    return Results;

  if (auto M = locateMacroAt(*IdentifierAtCursor, AST.getPreprocessor())) {
    SymbolDetails NewMacro;
    NewMacro.name = std::string(M->Name);
    llvm::SmallString<32> USR;
    if (!index::generateUSRForMacro(NewMacro.name, M->Info->getDefinitionLoc(),
                                    SM, USR)) {
      NewMacro.USR = std::string(USR);
      NewMacro.ID = SymbolID(NewMacro.USR);
    }
    Results.push_back(std::move(NewMacro));
  }

  return Results;
}

llvm::raw_ostream &operator<<(llvm::raw_ostream &OS, const LocatedSymbol &S) {
  OS << S.Name << ": " << S.PreferredDeclaration;
  if (S.Definition)
    OS << " def=" << *S.Definition;
  return OS;
}

llvm::raw_ostream &operator<<(llvm::raw_ostream &OS,
                              const ReferencesResult::Reference &R) {
  OS << R.Loc;
  if (R.Attributes & ReferencesResult::Declaration)
    OS << " [decl]";
  if (R.Attributes & ReferencesResult::Definition)
    OS << " [def]";
  if (R.Attributes & ReferencesResult::Override)
    OS << " [override]";
  return OS;
}

template <typename HierarchyItem>
static std::optional<HierarchyItem>
declToHierarchyItem(const NamedDecl &ND, llvm::StringRef TUPath) {
  ASTContext &Ctx = ND.getASTContext();
  auto &SM = Ctx.getSourceManager();
  SourceLocation NameLoc = nameLocation(ND, Ctx.getSourceManager());
  SourceLocation BeginLoc = SM.getFileLoc(ND.getBeginLoc());
  SourceLocation EndLoc = SM.getFileLoc(ND.getEndLoc());
  const auto DeclRange =
      toHalfOpenFileRange(SM, Ctx.getLangOpts(), {BeginLoc, EndLoc});
  if (!DeclRange)
    return std::nullopt;
  const auto FE = SM.getFileEntryRefForID(SM.getFileID(NameLoc));
  if (!FE)
    return std::nullopt;
  auto FilePath = getCanonicalPath(*FE, SM.getFileManager());
  if (!FilePath)
    return std::nullopt; // Not useful without a uri.

  Position NameBegin = sourceLocToPosition(SM, NameLoc);
  Position NameEnd = sourceLocToPosition(
      SM, Lexer::getLocForEndOfToken(NameLoc, 0, SM, Ctx.getLangOpts()));

  index::SymbolInfo SymInfo = index::getSymbolInfo(&ND);
  // FIXME: This is not classifying constructors, destructors and operators
  // correctly.
  SymbolKind SK = indexSymbolKindToSymbolKind(SymInfo);

  HierarchyItem HI;
  HI.name = printName(Ctx, ND);
  // FIXME: Populate HI.detail the way we do in symbolToHierarchyItem?
  HI.kind = SK;
  HI.range = Range{sourceLocToPosition(SM, DeclRange->getBegin()),
                   sourceLocToPosition(SM, DeclRange->getEnd())};
  HI.selectionRange = Range{NameBegin, NameEnd};
  if (!HI.range.contains(HI.selectionRange)) {
    // 'selectionRange' must be contained in 'range', so in cases where clang
    // reports unrelated ranges we need to reconcile somehow.
    HI.range = HI.selectionRange;
  }

  HI.uri = URIForFile::canonicalize(*FilePath, TUPath);

  return HI;
}

static std::optional<TypeHierarchyItem>
declToTypeHierarchyItem(const NamedDecl &ND, llvm::StringRef TUPath) {
  auto Result = declToHierarchyItem<TypeHierarchyItem>(ND, TUPath);
  if (Result) {
    Result->deprecated = ND.isDeprecated();
    // Compute the SymbolID and store it in the 'data' field.
    // This allows typeHierarchy/resolve to be used to
    // resolve children of items returned in a previous request
    // for parents.
    Result->data.symbolID = getSymbolID(&ND);
  }
  return Result;
}

static std::optional<CallHierarchyItem>
declToCallHierarchyItem(const NamedDecl &ND, llvm::StringRef TUPath) {
  auto Result = declToHierarchyItem<CallHierarchyItem>(ND, TUPath);
  if (!Result)
    return Result;
  if (ND.isDeprecated())
    Result->tags.push_back(SymbolTag::Deprecated);
  if (auto ID = getSymbolID(&ND))
    Result->data = ID.str();
  return Result;
}

template <typename HierarchyItem>
static std::optional<HierarchyItem> symbolToHierarchyItem(const Symbol &S,
                                                          PathRef TUPath) {
  auto Loc = symbolToLocation(S, TUPath);
  if (!Loc) {
    elog("Failed to convert symbol to hierarchy item: {0}", Loc.takeError());
    return std::nullopt;
  }
  HierarchyItem HI;
  HI.name = std::string(S.Name);
  HI.detail = S.Scope.empty() ? std::string()
                              : S.Scope.drop_back(2).str(); // Trailing "::"
  HI.kind = indexSymbolKindToSymbolKind(S.SymInfo);
  HI.selectionRange = Loc->range;
  // FIXME: Populate 'range' correctly
  // (https://github.com/clangd/clangd/issues/59).
  HI.range = HI.selectionRange;
  HI.uri = Loc->uri;

  return HI;
}

static std::optional<TypeHierarchyItem>
symbolToTypeHierarchyItem(const Symbol &S, PathRef TUPath) {
  auto Result = symbolToHierarchyItem<TypeHierarchyItem>(S, TUPath);
  if (Result) {
    Result->deprecated = (S.Flags & Symbol::Deprecated);
    Result->data.symbolID = S.ID;
  }
  return Result;
}

static std::optional<CallHierarchyItem>
symbolToCallHierarchyItem(const Symbol &S, PathRef TUPath) {
  auto Result = symbolToHierarchyItem<CallHierarchyItem>(S, TUPath);
  if (!Result)
    return Result;
  Result->data = S.ID.str();
  if (S.Flags & Symbol::Deprecated)
    Result->tags.push_back(SymbolTag::Deprecated);
  return Result;
}

static void fillSubTypes(const SymbolID &ID,
                         std::vector<TypeHierarchyItem> &SubTypes,
                         const SymbolIndex *Index, int Levels, PathRef TUPath) {
  RelationsRequest Req;
  Req.Subjects.insert(ID);
  Req.Predicate = RelationKind::BaseOf;
  Index->relations(Req, [&](const SymbolID &Subject, const Symbol &Object) {
    if (std::optional<TypeHierarchyItem> ChildSym =
            symbolToTypeHierarchyItem(Object, TUPath)) {
      if (Levels > 1) {
        ChildSym->children.emplace();
        fillSubTypes(Object.ID, *ChildSym->children, Index, Levels - 1, TUPath);
      }
      SubTypes.emplace_back(std::move(*ChildSym));
    }
  });
}

using RecursionProtectionSet = llvm::SmallPtrSet<const CXXRecordDecl *, 4>;

// Extracts parents from AST and populates the type hierarchy item.
static void fillSuperTypes(const CXXRecordDecl &CXXRD, llvm::StringRef TUPath,
                           TypeHierarchyItem &Item,
                           RecursionProtectionSet &RPSet) {
  Item.parents.emplace();
  Item.data.parents.emplace();
  // typeParents() will replace dependent template specializations
  // with their class template, so to avoid infinite recursion for
  // certain types of hierarchies, keep the templates encountered
  // along the parent chain in a set, and stop the recursion if one
  // starts to repeat.
  auto *Pattern = CXXRD.getDescribedTemplate() ? &CXXRD : nullptr;
  if (Pattern) {
    if (!RPSet.insert(Pattern).second) {
      return;
    }
  }

  for (const CXXRecordDecl *ParentDecl : typeParents(&CXXRD)) {
    if (std::optional<TypeHierarchyItem> ParentSym =
            declToTypeHierarchyItem(*ParentDecl, TUPath)) {
      fillSuperTypes(*ParentDecl, TUPath, *ParentSym, RPSet);
      Item.data.parents->emplace_back(ParentSym->data);
      Item.parents->emplace_back(std::move(*ParentSym));
    }
  }

  if (Pattern) {
    RPSet.erase(Pattern);
  }
}

std::vector<const CXXRecordDecl *> findRecordTypeAt(ParsedAST &AST,
                                                    Position Pos) {
  auto RecordFromNode = [&AST](const SelectionTree::Node *N) {
    std::vector<const CXXRecordDecl *> Records;
    if (!N)
      return Records;

    // Note: explicitReferenceTargets() will search for both template
    // instantiations and template patterns, and prefer the former if available
    // (generally, one will be available for non-dependent specializations of a
    // class template).
    auto Decls = explicitReferenceTargets(N->ASTNode, DeclRelation::Underlying,
                                          AST.getHeuristicResolver());
    for (const NamedDecl *D : Decls) {

      if (const VarDecl *VD = dyn_cast<VarDecl>(D)) {
        // If this is a variable, use the type of the variable.
        if (const auto *RD = VD->getType().getTypePtr()->getAsCXXRecordDecl())
          Records.push_back(RD);
        continue;
      }

      if (const CXXMethodDecl *Method = dyn_cast<CXXMethodDecl>(D)) {
        // If this is a method, use the type of the class.
        Records.push_back(Method->getParent());
        continue;
      }

      // We don't handle FieldDecl because it's not clear what behaviour
      // the user would expect: the enclosing class type (as with a
      // method), or the field's type (as with a variable).

      if (auto *RD = dyn_cast<CXXRecordDecl>(D))
        Records.push_back(RD);
    }
    return Records;
  };

  const SourceManager &SM = AST.getSourceManager();
  std::vector<const CXXRecordDecl *> Result;
  auto Offset = positionToOffset(SM.getBufferData(SM.getMainFileID()), Pos);
  if (!Offset) {
    llvm::consumeError(Offset.takeError());
    return Result;
  }
  SelectionTree::createEach(AST.getASTContext(), AST.getTokens(), *Offset,
                            *Offset, [&](SelectionTree ST) {
                              Result = RecordFromNode(ST.commonAncestor());
                              return !Result.empty();
                            });
  return Result;
}

// Return the type most associated with an AST node.
// This isn't precisely defined: we want "go to type" to do something useful.
static QualType typeForNode(const ASTContext &Ctx, const HeuristicResolver *H,
                            const SelectionTree::Node *N) {
  // If we're looking at a namespace qualifier, walk up to what it's qualifying.
  // (If we're pointing at a *class* inside a NNS, N will be a TypeLoc).
  while (N && N->ASTNode.get<NestedNameSpecifierLoc>())
    N = N->Parent;
  if (!N)
    return QualType();

  // If we're pointing at a type => return it.
  if (const TypeLoc *TL = N->ASTNode.get<TypeLoc>()) {
    if (llvm::isa<DeducedType>(TL->getTypePtr()))
      if (auto Deduced = getDeducedType(
              N->getDeclContext().getParentASTContext(), H, TL->getBeginLoc()))
        return *Deduced;
    // Exception: an alias => underlying type.
    if (llvm::isa<TypedefType>(TL->getTypePtr()))
      return TL->getTypePtr()->getLocallyUnqualifiedSingleStepDesugaredType();
    return TL->getType();
  }

  // Constructor initializers => the type of thing being initialized.
  if (const auto *CCI = N->ASTNode.get<CXXCtorInitializer>()) {
    if (const FieldDecl *FD = CCI->getAnyMember())
      return FD->getType();
    if (const Type *Base = CCI->getBaseClass())
      return QualType(Base, 0);
  }

  // Base specifier => the base type.
  if (const auto *CBS = N->ASTNode.get<CXXBaseSpecifier>())
    return CBS->getType();

  if (const Decl *D = N->ASTNode.get<Decl>()) {
    struct Visitor : ConstDeclVisitor<Visitor, QualType> {
      const ASTContext &Ctx;
      Visitor(const ASTContext &Ctx) : Ctx(Ctx) {}

      QualType VisitValueDecl(const ValueDecl *D) { return D->getType(); }
      // Declaration of a type => that type.
      QualType VisitTypeDecl(const TypeDecl *D) {
        return Ctx.getTypeDeclType(D);
      }
      // Exception: alias declaration => the underlying type, not the alias.
      QualType VisitTypedefNameDecl(const TypedefNameDecl *D) {
        return D->getUnderlyingType();
      }
      // Look inside templates.
      QualType VisitTemplateDecl(const TemplateDecl *D) {
        if (const auto *TD = D->getTemplatedDecl())
          return Visit(TD);
        // ConceptDecl doesn't have any associated templates nor types.
        return QualType();
      }
    } V(Ctx);
    return V.Visit(D);
  }

  if (const Stmt *S = N->ASTNode.get<Stmt>()) {
    struct Visitor : ConstStmtVisitor<Visitor, QualType> {
      // Null-safe version of visit simplifies recursive calls below.
      QualType type(const Stmt *S) { return S ? Visit(S) : QualType(); }

      // In general, expressions => type of expression.
      QualType VisitExpr(const Expr *S) {
        return S->IgnoreImplicitAsWritten()->getType();
      }
      QualType VisitMemberExpr(const MemberExpr *S) {
        // The `foo` in `s.foo()` pretends not to have a real type!
        if (S->getType()->isSpecificBuiltinType(BuiltinType::BoundMember))
          return Expr::findBoundMemberType(S);
        return VisitExpr(S);
      }
      // Exceptions for void expressions that operate on a type in some way.
      QualType VisitCXXDeleteExpr(const CXXDeleteExpr *S) {
        return S->getDestroyedType();
      }
      QualType VisitCXXPseudoDestructorExpr(const CXXPseudoDestructorExpr *S) {
        return S->getDestroyedType();
      }
      QualType VisitCXXThrowExpr(const CXXThrowExpr *S) {
        return S->getSubExpr()->getType();
      }
      QualType VisitCoyieldExpr(const CoyieldExpr *S) {
        return type(S->getOperand());
      }
      // Treat a designated initializer like a reference to the field.
      QualType VisitDesignatedInitExpr(const DesignatedInitExpr *S) {
        // In .foo.bar we want to jump to bar's type, so find *last* field.
        for (auto &D : llvm::reverse(S->designators()))
          if (D.isFieldDesignator())
            if (const auto *FD = D.getFieldDecl())
              return FD->getType();
        return QualType();
      }

      // Control flow statements that operate on data: use the data type.
      QualType VisitSwitchStmt(const SwitchStmt *S) {
        return type(S->getCond());
      }
      QualType VisitWhileStmt(const WhileStmt *S) { return type(S->getCond()); }
      QualType VisitDoStmt(const DoStmt *S) { return type(S->getCond()); }
      QualType VisitIfStmt(const IfStmt *S) { return type(S->getCond()); }
      QualType VisitCaseStmt(const CaseStmt *S) { return type(S->getLHS()); }
      QualType VisitCXXForRangeStmt(const CXXForRangeStmt *S) {
        return S->getLoopVariable()->getType();
      }
      QualType VisitReturnStmt(const ReturnStmt *S) {
        return type(S->getRetValue());
      }
      QualType VisitCoreturnStmt(const CoreturnStmt *S) {
        return type(S->getOperand());
      }
      QualType VisitCXXCatchStmt(const CXXCatchStmt *S) {
        return S->getCaughtType();
      }
      QualType VisitObjCAtThrowStmt(const ObjCAtThrowStmt *S) {
        return type(S->getThrowExpr());
      }
      QualType VisitObjCAtCatchStmt(const ObjCAtCatchStmt *S) {
        return S->getCatchParamDecl() ? S->getCatchParamDecl()->getType()
                                      : QualType();
      }
    } V;
    return V.Visit(S);
  }

  return QualType();
}

// Given a type targeted by the cursor, return one or more types that are more interesting
// to target.
static void unwrapFindType(
    QualType T, const HeuristicResolver* H, llvm::SmallVector<QualType>& Out) {
  if (T.isNull())
    return;

  // If there's a specific type alias, point at that rather than unwrapping.
  if (const auto* TDT = T->getAs<TypedefType>())
    return Out.push_back(QualType(TDT, 0));

  // Pointers etc => pointee type.
  if (const auto *PT = T->getAs<PointerType>())
    return unwrapFindType(PT->getPointeeType(), H, Out);
  if (const auto *RT = T->getAs<ReferenceType>())
    return unwrapFindType(RT->getPointeeType(), H, Out);
  if (const auto *AT = T->getAsArrayTypeUnsafe())
    return unwrapFindType(AT->getElementType(), H, Out);

  // Function type => return type.
  if (auto *FT = T->getAs<FunctionType>())
    return unwrapFindType(FT->getReturnType(), H, Out);
  if (auto *CRD = T->getAsCXXRecordDecl()) {
    if (CRD->isLambda())
      return unwrapFindType(CRD->getLambdaCallOperator()->getReturnType(), H,
                            Out);
    // FIXME: more cases we'd prefer the return type of the call operator?
    //        std::function etc?
  }

  // For smart pointer types, add the underlying type
  if (H)
    if (auto PointeeType = H->getPointeeType(T.getNonReferenceType());
        !PointeeType.isNull()) {
      unwrapFindType(PointeeType, H, Out);
      return Out.push_back(T);
    }

  return Out.push_back(T);
}

// Convenience overload, to allow calling this without the out-parameter
static llvm::SmallVector<QualType> unwrapFindType(
    QualType T, const HeuristicResolver* H) {
  llvm::SmallVector<QualType> Result;
  unwrapFindType(T, H, Result);
  return Result;
}

std::vector<LocatedSymbol> findType(ParsedAST &AST, Position Pos,
                                    const SymbolIndex *Index) {
  const SourceManager &SM = AST.getSourceManager();
  auto Offset = positionToOffset(SM.getBufferData(SM.getMainFileID()), Pos);
  std::vector<LocatedSymbol> Result;
  if (!Offset) {
    elog("failed to convert position {0} for findTypes: {1}", Pos,
         Offset.takeError());
    return Result;
  }
  // The general scheme is: position -> AST node -> type -> declaration.
  auto SymbolsFromNode =
      [&](const SelectionTree::Node *N) -> std::vector<LocatedSymbol> {
    std::vector<LocatedSymbol> LocatedSymbols;

    // NOTE: unwrapFindType might return duplicates for something like
    // unique_ptr<unique_ptr<T>>. Let's *not* remove them, because it gives you some
    // information about the type you may have not known before
    // (since unique_ptr<unique_ptr<T>> != unique_ptr<T>).
    for (const QualType &Type : unwrapFindType(
             typeForNode(AST.getASTContext(), AST.getHeuristicResolver(), N),
             AST.getHeuristicResolver()))
      llvm::copy(locateSymbolForType(AST, Type, Index),
                 std::back_inserter(LocatedSymbols));

    return LocatedSymbols;
  };
  SelectionTree::createEach(AST.getASTContext(), AST.getTokens(), *Offset,
                            *Offset, [&](SelectionTree ST) {
                              Result = SymbolsFromNode(ST.commonAncestor());
                              return !Result.empty();
                            });
  return Result;
}

std::vector<const CXXRecordDecl *> typeParents(const CXXRecordDecl *CXXRD) {
  std::vector<const CXXRecordDecl *> Result;

  // If this is an invalid instantiation, instantiation of the bases
  // may not have succeeded, so fall back to the template pattern.
  if (auto *CTSD = dyn_cast<ClassTemplateSpecializationDecl>(CXXRD)) {
    if (CTSD->isInvalidDecl())
      CXXRD = CTSD->getSpecializedTemplate()->getTemplatedDecl();
  }

  // Can't query bases without a definition.
  if (!CXXRD->hasDefinition())
    return Result;

  for (auto Base : CXXRD->bases()) {
    const CXXRecordDecl *ParentDecl = nullptr;

    const Type *Type = Base.getType().getTypePtr();
    if (const RecordType *RT = Type->getAs<RecordType>()) {
      ParentDecl = RT->getAsCXXRecordDecl();
    }

    if (!ParentDecl) {
      // Handle a dependent base such as "Base<T>" by using the primary
      // template.
      if (const TemplateSpecializationType *TS =
              Type->getAs<TemplateSpecializationType>()) {
        TemplateName TN = TS->getTemplateName();
        if (TemplateDecl *TD = TN.getAsTemplateDecl()) {
          ParentDecl = dyn_cast<CXXRecordDecl>(TD->getTemplatedDecl());
        }
      }
    }

    if (ParentDecl)
      Result.push_back(ParentDecl);
  }

  return Result;
}

std::vector<TypeHierarchyItem>
getTypeHierarchy(ParsedAST &AST, Position Pos, int ResolveLevels,
                 TypeHierarchyDirection Direction, const SymbolIndex *Index,
                 PathRef TUPath) {
  std::vector<TypeHierarchyItem> Results;
  for (const auto *CXXRD : findRecordTypeAt(AST, Pos)) {

    bool WantChildren = Direction == TypeHierarchyDirection::Children ||
                        Direction == TypeHierarchyDirection::Both;

    // If we're looking for children, we're doing the lookup in the index.
    // The index does not store relationships between implicit
    // specializations, so if we have one, use the template pattern instead.
    // Note that this needs to be done before the declToTypeHierarchyItem(),
    // otherwise the type hierarchy item would misleadingly contain the
    // specialization parameters, while the children would involve classes
    // that derive from other specializations of the template.
    if (WantChildren) {
      if (auto *CTSD = dyn_cast<ClassTemplateSpecializationDecl>(CXXRD))
        CXXRD = CTSD->getTemplateInstantiationPattern();
    }

    std::optional<TypeHierarchyItem> Result =
        declToTypeHierarchyItem(*CXXRD, AST.tuPath());
    if (!Result)
      continue;

    RecursionProtectionSet RPSet;
    fillSuperTypes(*CXXRD, AST.tuPath(), *Result, RPSet);

    if (WantChildren && ResolveLevels > 0) {
      Result->children.emplace();

      if (Index) {
        if (auto ID = getSymbolID(CXXRD))
          fillSubTypes(ID, *Result->children, Index, ResolveLevels, TUPath);
      }
    }
    Results.emplace_back(std::move(*Result));
  }

  return Results;
}

std::optional<std::vector<TypeHierarchyItem>>
superTypes(const TypeHierarchyItem &Item, const SymbolIndex *Index) {
  std::vector<TypeHierarchyItem> Results;
  if (!Item.data.parents)
    return std::nullopt;
  if (Item.data.parents->empty())
    return Results;
  LookupRequest Req;
  llvm::DenseMap<SymbolID, const TypeHierarchyItem::ResolveParams *> IDToData;
  for (const auto &Parent : *Item.data.parents) {
    Req.IDs.insert(Parent.symbolID);
    IDToData[Parent.symbolID] = &Parent;
  }
  Index->lookup(Req, [&Item, &Results, &IDToData](const Symbol &S) {
    if (auto THI = symbolToTypeHierarchyItem(S, Item.uri.file())) {
      THI->data = *IDToData.lookup(S.ID);
      Results.emplace_back(std::move(*THI));
    }
  });
  return Results;
}

std::vector<TypeHierarchyItem> subTypes(const TypeHierarchyItem &Item,
                                        const SymbolIndex *Index) {
  std::vector<TypeHierarchyItem> Results;
  fillSubTypes(Item.data.symbolID, Results, Index, 1, Item.uri.file());
  for (auto &ChildSym : Results)
    ChildSym.data.parents = {Item.data};
  return Results;
}

void resolveTypeHierarchy(TypeHierarchyItem &Item, int ResolveLevels,
                          TypeHierarchyDirection Direction,
                          const SymbolIndex *Index) {
  // We only support typeHierarchy/resolve for children, because for parents
  // we ignore ResolveLevels and return all levels of parents eagerly.
  if (!Index || Direction == TypeHierarchyDirection::Parents ||
      ResolveLevels == 0)
    return;

  Item.children.emplace();
  fillSubTypes(Item.data.symbolID, *Item.children, Index, ResolveLevels,
               Item.uri.file());
}

std::vector<CallHierarchyItem>
prepareCallHierarchy(ParsedAST &AST, Position Pos, PathRef TUPath) {
  std::vector<CallHierarchyItem> Result;
  const auto &SM = AST.getSourceManager();
  auto Loc = sourceLocationInMainFile(SM, Pos);
  if (!Loc) {
    elog("prepareCallHierarchy failed to convert position to source location: "
         "{0}",
         Loc.takeError());
    return Result;
  }
  for (const NamedDecl *Decl : getDeclAtPosition(AST, *Loc, {})) {
    if (!(isa<DeclContext>(Decl) &&
          cast<DeclContext>(Decl)->isFunctionOrMethod()) &&
        Decl->getKind() != Decl::Kind::FunctionTemplate &&
        !(Decl->getKind() == Decl::Kind::Var &&
          !cast<VarDecl>(Decl)->isLocalVarDecl()) &&
        Decl->getKind() != Decl::Kind::Field &&
        Decl->getKind() != Decl::Kind::EnumConstant)
      continue;
    if (auto CHI = declToCallHierarchyItem(*Decl, AST.tuPath()))
      Result.emplace_back(std::move(*CHI));
  }
  return Result;
}

std::vector<CallHierarchyIncomingCall>
incomingCalls(const CallHierarchyItem &Item, const SymbolIndex *Index) {
  std::vector<CallHierarchyIncomingCall> Results;
  if (!Index || Item.data.empty())
    return Results;
  auto ID = SymbolID::fromStr(Item.data);
  if (!ID) {
    elog("incomingCalls failed to find symbol: {0}", ID.takeError());
    return Results;
  }
  // In this function, we find incoming calls based on the index only.
  // In principle, the AST could have more up-to-date information about
  // occurrences within the current file. However, going from a SymbolID
  // to an AST node isn't cheap, particularly when the declaration isn't
  // in the main file.
  // FIXME: Consider also using AST information when feasible.
  auto QueryIndex = [&](llvm::DenseSet<SymbolID> IDs, bool MightNeverCall) {
    RefsRequest Request;
    Request.IDs = std::move(IDs);
    Request.WantContainer = true;
    // We could restrict more specifically to calls by introducing a new
    // RefKind, but non-call references (such as address-of-function) can still
    // be interesting as they can indicate indirect calls.
    Request.Filter = RefKind::Reference;
    // Initially store the ranges in a map keyed by SymbolID of the caller.
    // This allows us to group different calls with the same caller
    // into the same CallHierarchyIncomingCall.
    llvm::DenseMap<SymbolID, std::vector<Location>> CallsIn;
    // We can populate the ranges based on a refs request only. As we do so, we
    // also accumulate the container IDs into a lookup request.
    LookupRequest ContainerLookup;
    Index->refs(Request, [&](const Ref &R) {
      auto Loc = indexToLSPLocation(R.Location, Item.uri.file());
      if (!Loc) {
        elog("incomingCalls failed to convert location: {0}", Loc.takeError());
        return;
      }
      CallsIn[R.Container].push_back(*Loc);

      ContainerLookup.IDs.insert(R.Container);
    });
    // Perform the lookup request and combine its results with CallsIn to
    // get complete CallHierarchyIncomingCall objects.
    Index->lookup(ContainerLookup, [&](const Symbol &Caller) {
      auto It = CallsIn.find(Caller.ID);
      assert(It != CallsIn.end());
      if (auto CHI = symbolToCallHierarchyItem(Caller, Item.uri.file())) {
        std::vector<Range> FromRanges;
        for (const Location &L : It->second) {
          if (L.uri != CHI->uri) {
            // Call location not in same file as caller.
            // This can happen in some edge cases. There's not much we can do,
            // since the protocol only allows returning ranges interpreted as
            // being in the caller's file.
            continue;
          }
          FromRanges.push_back(L.range);
        }
        Results.push_back(CallHierarchyIncomingCall{
            std::move(*CHI), std::move(FromRanges), MightNeverCall});
      }
    });
  };
  QueryIndex({ID.get()}, false);
  // In the case of being a virtual function we also want to return
  // potential calls through the base function.
  if (Item.kind == SymbolKind::Method) {
    llvm::DenseSet<SymbolID> IDs;
    RelationsRequest Req{{ID.get()}, RelationKind::OverriddenBy, std::nullopt};
    Index->reverseRelations(Req, [&](const SymbolID &, const Symbol &Caller) {
      IDs.insert(Caller.ID);
    });
    QueryIndex(std::move(IDs), true);
  }
  // Sort results by name of container.
  llvm::sort(Results, [](const CallHierarchyIncomingCall &A,
                         const CallHierarchyIncomingCall &B) {
    return A.from.name < B.from.name;
  });
  return Results;
}

std::vector<CallHierarchyOutgoingCall>
outgoingCalls(const CallHierarchyItem &Item, const SymbolIndex *Index) {
  std::vector<CallHierarchyOutgoingCall> Results;
  if (!Index || Item.data.empty())
    return Results;
  auto ID = SymbolID::fromStr(Item.data);
  if (!ID) {
    elog("outgoingCalls failed to find symbol: {0}", ID.takeError());
    return Results;
  }
  // In this function, we find outgoing calls based on the index only.
  ContainedRefsRequest Request;
  Request.ID = *ID;
  // Initially store the ranges in a map keyed by SymbolID of the callee.
  // This allows us to group different calls to the same function
  // into the same CallHierarchyOutgoingCall.
  llvm::DenseMap<SymbolID, std::vector<Location>> CallsOut;
  // We can populate the ranges based on a refs request only. As we do so, we
  // also accumulate the callee IDs into a lookup request.
  LookupRequest CallsOutLookup;
  Index->containedRefs(Request, [&](const auto &R) {
    auto Loc = indexToLSPLocation(R.Location, Item.uri.file());
    if (!Loc) {
      elog("outgoingCalls failed to convert location: {0}", Loc.takeError());
      return;
    }
    auto It = CallsOut.try_emplace(R.Symbol, std::vector<Location>{}).first;
    It->second.push_back(*Loc);

    CallsOutLookup.IDs.insert(R.Symbol);
  });
  // Perform the lookup request and combine its results with CallsOut to
  // get complete CallHierarchyOutgoingCall objects.
  Index->lookup(CallsOutLookup, [&](const Symbol &Callee) {
    // The containedRefs request should only return symbols which are
    // function-like, i.e. symbols for which references to them can be "calls".
    using SK = index::SymbolKind;
    auto Kind = Callee.SymInfo.Kind;
    assert(Kind == SK::Function || Kind == SK::InstanceMethod ||
           Kind == SK::ClassMethod || Kind == SK::StaticMethod ||
           Kind == SK::Constructor || Kind == SK::Destructor ||
           Kind == SK::ConversionFunction);
    (void)Kind;
    (void)SK::Function;

    auto It = CallsOut.find(Callee.ID);
    assert(It != CallsOut.end());
    if (auto CHI = symbolToCallHierarchyItem(Callee, Item.uri.file())) {
      std::vector<Range> FromRanges;
      for (const Location &L : It->second) {
        if (L.uri != Item.uri) {
          // Call location not in same file as the item that outgoingCalls was
          // requested for. This can happen when Item is a declaration separate
          // from the implementation. There's not much we can do, since the
          // protocol only allows returning ranges interpreted as being in
          // Item's file.
          continue;
        }
        FromRanges.push_back(L.range);
      }
      Results.push_back(
          CallHierarchyOutgoingCall{std::move(*CHI), std::move(FromRanges)});
    }
  });
  // Sort results by name of the callee.
  llvm::sort(Results, [](const CallHierarchyOutgoingCall &A,
                         const CallHierarchyOutgoingCall &B) {
    return A.to.name < B.to.name;
  });
  return Results;
}

llvm::DenseSet<const Decl *> getNonLocalDeclRefs(ParsedAST &AST,
                                                 const FunctionDecl *FD) {
  if (!FD->hasBody())
    return {};
  llvm::DenseSet<const Decl *> DeclRefs;
  findExplicitReferences(
      FD,
      [&](ReferenceLoc Ref) {
        for (const Decl *D : Ref.Targets) {
          if (!index::isFunctionLocalSymbol(D) && !D->isTemplateParameter() &&
              !Ref.IsDecl)
            DeclRefs.insert(D);
        }
      },
      AST.getHeuristicResolver());
  return DeclRefs;
}

} // namespace clangd
} // namespace clang
