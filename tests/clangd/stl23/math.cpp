// Exercise the SDK's alternative math implementation without alias macros.
#include <__msvc_math.hpp>
#include <type_traits>
#include <limits>
#include <cstdio>

static_assert(std::is_same_v<decltype(__builtin_islessf(1.f, 2.f)), int>);
static_assert(std::is_same_v<decltype(__builtin_fpclassifyl(0, 1, 2, 3, 4, 1.L)), int>);
static_assert(!__builtin_islessf(1., 1.00000000001));
static_assert(__builtin_islessl(1., 1.00000000001));
static_assert(__builtin_islessf(1, 2));
static_assert(__builtin_fpclassifyl(11, 12, 13, 14, 15, 1.L) == 13);
static_assert(__builtin_fpclassifyf(11, 12, 13, 14, 15, -0.f) == 15);

template<class T> int check() {
    using L = std::numeric_limits<T>;
    volatile T values[] = {T(-1), T(-0.), T(0), T(1), L::denorm_min(),
                           L::infinity(), -L::infinity(), L::quiet_NaN()};
    const int categories[] = {FP_NORMAL, FP_ZERO, FP_ZERO, FP_NORMAL, FP_SUBNORMAL,
                              FP_INFINITE, FP_INFINITE, FP_NAN};
    for (int i = 0; i < 8; ++i) {
        T x = values[i];
        if (::fpclassify(x) != categories[i] || ::isnan(x) != (i == 7) ||
            ::isinf(x) != (i == 5 || i == 6) || ::isfinite(x) != (i < 5) ||
            ::isnormal(x) != (i == 0 || i == 3))
            return 1;
        for (int j = 0; j < 8; ++j) {
            T y = values[j];
            bool unordered = i == 7 || j == 7;
            if (::isgreater(x, y) != (x > y) || ::isgreaterequal(x, y) != (x >= y) ||
                ::isless(x, y) != (x < y) || ::islessequal(x, y) != (x <= y) ||
                ::islessgreater(x, y) != (!unordered && x != y) ||
                ::isunordered(x, y) != unordered)
                return 2;
        }
    }
    return 0;
}

int main() {
    if (check<float>() || check<double>() || check<long double>())
        return 1;
    std::puts("24 classifications and 192 ordered/unordered pairs passed");
}
