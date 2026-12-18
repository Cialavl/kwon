#include <cmath>
#include <cinttypes>
#include <limits>

static_assert(__cpp_lib_constexpr_cmath >= 202202L);
static_assert(std::fpclassify(0.0L) == FP_ZERO);
static_assert(std::isnormal(2.0f));
static_assert(std::isless(1.0f, 2.0f));
static_assert(std::floor(-1.25) == -2.0);
static_assert(std::abs(-3.5f) == 3.5f);

template<class T>
constexpr bool output_parameters() {
    int e = 0;
    T whole = 0;
    if (std::frexp(T(-8), &e) != T(-0.5) || e != 4)
        return false;
    if (std::modf(T(-1.75), &whole) != T(-0.75) || whole != -1)
        return false;
    if (!std::signbit(std::modf(T(-2), &whole)) || whole != -2)
        return false;
    int q = 0;
    if (std::remquo(T(7), T(4), &q) != -1 || q != 2)
        return false;
    if (std::remquo(T(-9.5), T(1), &q) != T(0.5) || q != -2)
        return false;
    if (std::remquo(T(8.5), T(-1), &q) != T(0.5) || q != 0)
        return false;
    return std::remquo(T(0x1p100), T(3), &q) == 1 && q == 5;
}

template<class T>
constexpr bool arithmetic() {
    using Limits = std::numeric_limits<T>;
    return std::ilogb(T(8)) == 3 && std::logb(T(0.25)) == -2 &&
           std::ldexp(T(1), 3) == 8 && std::scalbn(T(2), -1) == 1 &&
           std::scalbln(T(1), 3L) == 8 && std::lround(T(-1.5)) == -2 &&
           std::llround(T(2.5)) == 3 && std::fmod(T(7), T(4)) == 3 &&
           std::remainder(T(7), T(4)) == -1 && std::fdim(T(1), T(2)) == 0 &&
           std::fdim(T(3), T(1)) == 2 && std::nextafter(T(1), T(2)) == 1 + Limits::epsilon() &&
           std::nexttoward(T(1), 2.L) == 1 + Limits::epsilon() &&
           std::fma(T(3), T(4), T(5)) == 17 && std::copysign(T(7), T(-0.)) == -7 &&
           std::fabs(T(-1)) == 1 && std::signbit(std::nextafter(T(0), T(-0.)));
}

static_assert(arithmetic<float>() && output_parameters<float>());
static_assert(arithmetic<double>() && output_parameters<double>());
static_assert(arithmetic<long double>() && output_parameters<long double>());
static_assert(std::nexttoward(1.f, 1.L + 0x1p-40L) > 1.f);
static_assert(std::fma(1. + 0x1p-40, 1. - 0x1p-40, -1.) == -0x1p-80);
static_assert(std::div(7, 3).rem == 1 && std::imaxdiv(-7, 3).quot == -2);
int main() {}
