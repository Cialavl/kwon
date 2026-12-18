// Semantic probes for dependent expressions. This TU is never linked or executed.
#ifndef KWON_SDK_PREAMBLE
#include <algorithm>
#include <chrono>
#include <execution>
#include <format>
#include <functional>
#include <iomanip>
#include <iostream>
#include <map>
#include <mdspan>
#include <numeric>
#include <optional>
#include <random>
#include <ranges>
#include <regex>
#include <safeint.h>
#include <set>
#include <sstream>
#include <unordered_set>
#include <unordered_map>
#include <variant>
#include <vector>
using KwonElement = int;
using KwonChar = char;
#endif

namespace kwon_sdk {
// The formatted I/O overloads can use different intermediate value types.
// Exercise the complete arithmetic input/output set for each character type.
template<class Stream, class... Numbers>
void transfer(Stream& stream, Numbers... values) {
    ((stream << values), ...);
    ((stream >> values), ...);
}

template<class A, class B>
void arithmetic(A a, B b) {
    msl::utilities::SafeInt<A> x(a);
    x += b;
    x -= b;
    x *= b;
    x /= b;
    x %= b;
    (void)(b - x);
    (void)(b / msl::utilities::SafeInt<A>(A{1}));
    if constexpr (std::is_signed_v<A>) (void)-x;
    (void)(x < b);
    (void)(x == b);
    (void)static_cast<B>(x);
}

template<class A>
void mixed(A a) {
    arithmetic(a, short{1});
    arithmetic(a, static_cast<unsigned short>(1));
    arithmetic(a, 1);
    arithmetic(a, 1u);
    arithmetic(a, 1LL);
    arithmetic(a, 1ULL);
}

template<class T, size_t... I>
void visit_storage(std::index_sequence<I...>) {
    std::variant<std::conditional_t<(I >= 0), T, void>...> storage;
    ((void)std::get_if<I>(&storage), ...);
}

template<class Assoc, class T>
void exercise(Assoc& data, T key) {
    Assoc other(data);
    data.merge(other);
    other = data;
    auto it = data.find(key);
    (void)data.count(key);
    (void)data.contains(key);
    (void)data.equal_range(key);
    if (it != data.end()) {
        auto node = data.extract(it);
        data.insert(std::move(node));
    }
    if constexpr (requires { data.bucket(key); }) {
        data.rehash(64);
        data.reserve(500);
        (void)data.bucket_size(data.bucket(key));
    } else {
        (void)data.lower_bound(key);
        (void)data.upper_bound(key);
    }
    data.swap(other);
    data.erase(data.begin(), data.end());
}

void instantiate() {
    using T = KwonElement;
    using C = KwonChar;
    using S = std::basic_string<C>;
    mixed(T{});
    mixed(static_cast<signed char>(2));
    mixed(static_cast<unsigned char>(2));
    (void) (5 % msl::utilities::SafeInt<int>(2));
    mixed(7LL);
    mixed(7ULL);
    mixed(short{3});
    mixed(static_cast<unsigned short>(3));
    mixed(7);
    mixed(7u);
    mixed(7L);
    mixed(7UL);
    S pattern(3, C('x'));
    std::basic_stringstream<C> io;
    transfer(io, false, short{}, static_cast<unsigned short>(0),
        0, 0u, 0L, 0UL, 0LL, 0ULL, 0.f, 0., 0.L, static_cast<void*>(nullptr));
    io << std::boolalpha << true << T{} << 1.5 << std::setw(12) << pattern << std::endl;
    io.str(pattern);
    T n{};
    C ch{};
    io >> ch >> n >> pattern;
    io.seekg(0);
    io.read(&ch, 1);
    io.put(ch).write(&ch, 1).flush();
    io.unget().putback(ch).ignore(1);
    (void)io.peek();
    std::getline(io, pattern);
    std::basic_regex<C> expression(pattern);
    std::match_results<typename S::const_iterator> matches;
    (void)std::regex_search(pattern, matches, expression);
    (void)std::regex_match(pattern, matches, expression);
    (void)std::regex_replace(pattern, expression, pattern);
    std::vector<T> values(100);
    std::vector<bool> flags(100);
    std::transform(flags.begin(), flags.end(), flags.begin(), std::logical_not<bool>{});
    std::fill(flags.begin(), flags.end(), true);
    std::reverse(flags.begin(), flags.end());
    auto other = flags;
    std::copy(flags.begin(), flags.end(), other.begin());
    (void)std::find(flags.begin(), flags.end(), false);
    (void)std::count(flags.begin(), flags.end(), false);
    std::sort(std::execution::par, values.begin(), values.end());
    std::for_each(std::execution::par, values.begin(), values.end(), [](T& v) { ++v; });
    std::inclusive_scan(std::execution::par, values.begin(), values.end(), values.begin());
    (void)std::reduce(std::execution::par, values.begin(), values.end(), T{});
    auto par = std::execution::par;
    auto a = values.begin(), b = values.end();
    std::vector<T> temp(values.size()*2);
    auto dest = temp.begin();
    auto even = [](T v) { return v%2 == 0; };
    std::transform(par, a, b, dest, std::negate<T>{});
    std::copy_if(par, a, b, dest, even);
    std::exclusive_scan(par, a, b, dest, T{});
    (void)std::minmax_element(par, a, b);
    (void)std::find_if(par, a, b, even);
    (void)std::search(par, a, b, a, b);
    (void)std::mismatch(par, a, b, a, b);
    (void)std::count_if(par, a, b, even);
    (void)std::is_sorted(par, a, b);
    (void)std::is_partitioned(par, a, b, even);
    std::merge(par, a, b, a, b, dest);
    std::stable_sort(par, a, b);
    std::stable_partition(par, a, b, even);
    std::reverse(par, a, b);
    std::rotate(par, a, a + 1, b);
    (void)std::unique(par, a, b);
    std::map<T,T> m{{n,n}};
    std::set<T> s{n};
    std::unordered_set<T> us{n};
    std::unordered_map<T,T> um{{n,n}};
    exercise(m,n);
    exercise(s,n);
    exercise(us,n);
    exercise(um,n);
    for (T v : values) {
        s.emplace(v);
        m[v] = v;
        us.emplace(v);
        um[v] = v;
        m.erase(v);
        us.erase(v);
    }
    std::optional<S> opt(pattern);
    opt.value().append(pattern);
    opt.emplace();
    opt.reset();
    using V = std::variant<T,S,C,double>;
    V variant(pattern);
    std::visit([](const auto&) {}, variant);
    (void)std::get<1>(variant);
    visit_storage<T>(std::make_index_sequence<65>{});
    visit_storage<S>(std::make_index_sequence<65>{});
    std::mt19937 gen;
    std::uniform_int_distribution<T> dist;
    (void)std::uniform_int_distribution<short>{};
    (void)std::uniform_int_distribution<unsigned short>{};
    (void)std::uniform_int_distribution<int>{};
    (void)std::uniform_int_distribution<unsigned int>{};
    (void)std::uniform_int_distribution<long>{};
    (void)std::uniform_int_distribution<unsigned long>{};
    (void)std::uniform_int_distribution<long long>{};
    (void)std::uniform_int_distribution<unsigned long long>{};
    std::normal_distribution<double> normal;
    io << gen << dist << normal;
    io >> gen >> dist >> normal;
    (void)dist(gen);
    (void)normal(gen);
    std::mdspan<T, std::dextents<size_t,2>> grid(values.data(), 10, 10);
    grid[1,1] = n;
    (void)grid.size();
    (void)grid.stride(0);
    std::mdspan<T, std::extents<size_t,10,10>,std::layout_left> column(values.data());
    column[0,0] = grid[2,3];
    (void)column.mapping().required_span_size();
    (void)std::format("{} {:.3f} {:x} {}", n, 2.5, n, true);
    (void)std::format(L"{} {:.3f} {:x} {}", n, 2.5, n, true);
    std::chrono::year_month_day date{};
    std::istringstream input("2026-01-01");
    input >> std::chrono::parse("%F", date);
    (void)std::format("{:%F}", date);
    (void)std::format("{:%T}", std::chrono::seconds(1));
    auto filtered = values | std::views::filter(even) | std::views::transform(std::negate<T>{});
    std::ranges::copy(filtered, dest);
    for (auto item : std::views::zip(values, temp)) (void)item;
    for (auto&& piece : values | std::views::chunk(4)) (void)piece.size();
    for (auto&& piece : values | std::views::slide(4)) (void)piece.size();
    for (auto&& piece : values | std::views::split(T{})) (void)piece.empty();
    for (auto item : values | std::views::stride(2)) (void)item;
    for (auto item : values | std::views::enumerate) (void)item;
}
}
