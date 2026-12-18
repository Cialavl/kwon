#include <type_traits>
#include <cstdio>

struct A { int x; int y; char z; };
struct B { int i; int j; int k; };
struct C { char c; int i; };
union U { int i; float f; };
struct V { virtual void f() {} int x; };

template<class T, class M>
constexpr bool first(M T::*p) noexcept {
    return __is_pointer_interconvertible_with_class(T, p);
}
template<class T, class W, class M, class N>
constexpr bool matches(M T::*p, N W::*q) noexcept {
    return __is_corresponding_member(T, W, p, q);
}
static_assert(first(&A::x));
static_assert(!first(&A::y));
static_assert(!first(static_cast<int A::*>(nullptr)));
static_assert(!first(&V::x));
static_assert(first(&U::i) && first(&U::f));
static_assert(matches(&A::x, &B::i));
static_assert(matches(&A::y, &B::j));
static_assert(!matches(&A::x, &B::j));
static_assert(!matches(&A::y, &C::i));
static_assert(!matches(&A::z, &B::k));
static_assert(!matches(static_cast<int A::*>(nullptr), &B::i));
constexpr bool same_union = matches(&U::i, &U::i);

int main() {
    std::printf("same union %d\n", static_cast<int>(same_union));
    std::puts("member traits passed");
}
