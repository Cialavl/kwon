// Independent declaration check for UCRT integer helper specializations.
// Keep this translation unit out of the editor index. Never execute it.
#include <safeint.h>

namespace {
using namespace msl::utilities;

template<class T, class U>
void check_pair(T x, U y) {
    T result{};
    (void) SafeCast(y, result);
    (void) SafeEquals(x, y);
    (void) SafeNotEquals(x, y);
    (void) SafeGreaterThan(x, y);
    (void) SafeGreaterThanEquals(x, y);
    (void) SafeLessThan(x, y);
    (void) SafeLessThanEquals(x, y);
    (void) SafeModulus(x, y, result);
    (void) SafeMultiply(x, y, result);
    (void) SafeAdd(x, y, result);
    (void) SafeSubtract(x, y, result);
    (void) SafeDivide(x, y, result);

    SafeInt<T> a(x);
    SafeInt<U> b(y);
    SafeInt<T> c(b);
    (void) static_cast<char>(a);
    (void) static_cast<signed char>(a);
    (void) static_cast<unsigned char>(a);
    (void) static_cast<unsigned short>(a);
    (void) (a <= y);
    (void) (a >= y);
    (void) (a > y);
    (void) (a != y);
    (void) (x < b);
    (void) (x == b);
    (void) (x <= b);
    (void) (x > b);
    (void) (x >= b);
    (void) (x != b);
    (void) (a + y);
    (void) (a - y);
    (void) (a * y);
    (void) (a / y);
    (void) (a % y);
    (void) (a & y);
    (void) (a | y);
    (void) (a ^ y);
    (void) (x + b);
    (void) (x * b);
    (void) (x % b);
    (void) (x & b);
    (void) (x | b);
    (void) (x ^ b);
    a += b;
    a -= b;
    a *= b;
    a /= b;
    a %= b;
    a &= b;
    a |= b;
    a ^= b;
    a &= y;
    a |= y;
    a ^= y;
    x += b;
    x -= b;
    x *= b;
    x /= b;
    x %= b;
    x &= b;
    x |= b;
    x ^= b;
    (void) (a * c);
    (void) (a / c);
    (void) (a % c);
    (void) (a + c);
    (void) (a - c);
}

template<class T, class... U>
void row() {
    (check_pair(T{2}, U{1}), ...);
}

template<class... T>
void matrix() {
    (row<T, T...>(), ...);
}

void check_integers() {
    matrix<signed char, unsigned char, short, unsigned short, int, unsigned, long long, unsigned long long>();
}
}
