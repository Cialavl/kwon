// Exercise the C++23 APIs advertised by the Windows STL, including template bodies.
#include <algorithm>
#include <array>
#include <bit>
#include <bitset>
#include <charconv>
#include <cmath>
#include <expected>
#include <flat_map>
#include <flat_set>
#include <format>
#include <functional>
#include <generator>
#include <ios>
#include <map>
#include <mdspan>
#include <memory>
#include <numeric>
#include <optional>
#include <print>
#include <queue>
#include <ranges>
#include <spanstream>
#include <stacktrace>
#include <stdatomic.h>
#include <string>
#include <thread>
#include <tuple>
#include <type_traits>
#include <typeinfo>
#include <utility>
#include <vector>
#include <version>

namespace r = std::ranges;
namespace v = std::views;
using Vec = std::vector<int>;
using std::same_as;
using std::string;
static_assert(__cplusplus == 202302L && _MSVC_LANG == 202302L);

enum class Color : unsigned { red = 7 };
static_assert(std::is_scoped_enum_v<Color> && std::to_underlying(Color::red) == 7u);
static_assert(std::byteswap(0x12345678u) == 0x78563412u);
static_assert(std::bitset<9>{3}.flip().count() == 7);
static_assert(typeid(Color) != typeid(unsigned));
static_assert(std::is_implicit_lifetime_v<int>);
static_assert(std::reference_constructs_from_temporary_v<const int&, double>);
static_assert(std::reference_converts_from_temporary_v<const int&, double>);
static_assert(same_as<decltype(std::forward_like<const Color&&>(std::declval<int&>())), const int&&>);
static_assert(std::invoke_r<long long>([] { return 7; }) == 7);
static_assert(std::bind_back(std::minus<>{}, 2)(9) == 7);
static_assert(std::string_view("abcdef").contains("bc"));
static_assert(std::optional{3}.and_then([](int x) { return std::optional{x + 1}; }) == 4);
static_assert(std::expected<int, int>(std::unexpect, 2)
                  .transform_error([](int x) { return x + 1; }).error() == 3);
static_assert(std::expected<int, int>(7).transform([](int x) { return x * x; }) == 49);
static_assert(std::ios::noreplace != std::ios::openmode{});
static_assert(std::formattable<std::thread::id, char>);
static_assert(std::formattable<std::stacktrace_entry, char>);
static_assert(noexcept(std::unreachable()));

constexpr bool constants() {
    char buf[12]{};
    auto [end, error] = std::to_chars(buf, buf + 12, 711);
    int x = 0;
    auto [last, ec] = std::from_chars(buf, end, x);
    return error == std::errc{} && ec == std::errc{} && last == end &&
           x == *std::make_unique<int>(711);
}
static_assert(constants());

std::generator<int> numbers() {
    co_yield 2;
    co_yield 4;
}

void assign(int** p) { *p = new int(21); }
#define CHECK(expr) do { if (!(expr)) return __LINE__; } while (false)

int main() {
    Vec a{1, 2, 3, 4};
    std::queue<int> q(a.begin(), a.end());
    CHECK(q.front() == 1 && q.back() == 4);
    std::allocator<int> alloc;
    auto [ptr, capacity] = alloc.allocate_at_least(7);
    CHECK(capacity >= 7);
    alloc.deallocate(ptr, capacity);
    std::map<string, int, std::less<>> dict{{"alpha", 1}};
    CHECK(dict.erase(std::string_view("alpha")) == 1);
    std::flat_map<int, int> map{{3, 4}, {1, 2}};
    std::flat_set<int> set{3, 1, 3};
    CHECK(map.at(3) == 4 && set.size() == 2 && *set.begin() == 1);
    Vec b(std::from_range, a | v::take(2));
    b.append_range(a | v::drop(2));
    CHECK(b == a);
    string s;
    s.resize_and_overwrite(5, [](char* p, std::size_t) { p[0] = 'x'; return 1; });
    CHECK(s == "x" && s.contains('x'));
    CHECK(std::format("{}", a) == "[1, 2, 3, 4]");
    auto trace = std::stacktrace::current(0, 1);
    CHECK(trace.size() <= 1);
    std::move_only_function<int()> fn = [p = std::make_unique<int>(9)] { return *p; };
    std::unique_ptr<int> out;
    assign(std::out_ptr(out));
    CHECK(fn() == 9 && *out == 21);
    int data[6]{};
    std::mdspan<int, std::extents<std::size_t, 2, 3>> m(data);
    m[1, 2] = 8;
    CHECK(data[5] == 8);
    char storage[8]{};
    std::ospanstream stream(storage);
    stream << 37;
    CHECK(std::string_view(stream.span().data(), stream.span().size()) == "37");
    _Atomic(int) counter{1};
    CHECK(counter.fetch_add(2) == 1 && counter.load() == 3);
    auto sum = std::apply(std::plus<>{}, std::array{2, 3});
    CHECK(sum == 5);
    CHECK(r::to<Vec>(numbers()) == Vec({2, 4}));
    static_assert(same_as<r::range_reference_t<decltype(a | v::as_const)>, const int&>);
    static_assert(same_as<r::range_reference_t<decltype(a | v::as_rvalue)>, int&&>);
    CHECK(r::size(v::cartesian_product(a, a)) == 16);
    CHECK(r::distance(a | v::chunk(2)) == 2);
    CHECK(r::distance(a | v::chunk_by(std::less<>{})) == 1);
    CHECK(r::contains(a, 3) && r::contains_subrange(a, std::array{2, 3}));
    auto [index, element] = *(a | v::enumerate).begin();
    CHECK(index == 0 && element == 1);
    CHECK(r::find_last(a, 3).begin() == a.begin() + 2);
    CHECK(r::fold_left(a, 0, std::plus<>{}) == 10);
    CHECK(r::iota(b, 3).value == 7 && b.front() == 3);
    Vec pair[]{Vec{1, 2}, Vec{3}};
    CHECK(r::to<Vec>(pair | v::join_with(0)) == Vec({1, 2, 0, 3}));
    CHECK(r::to<Vec>(v::repeat(5, 2)) == Vec({5, 5}));
    CHECK(r::distance(a | v::slide(2)) == 3);
    CHECK(r::starts_with(a, std::array{1, 2}) && r::ends_with(a, std::array{3, 4}));
    CHECK(r::to<Vec>(a | v::stride(2)) == Vec({1, 3}));
    CHECK(r::size(v::zip(a, b)) == 4 && *v::zip_transform(std::plus<>{}, a, b).begin() == 4);
    CHECK(r::size(a | v::adjacent<2>) == 3);
    CHECK(r::shift_left(b, 1).size() == 3 && b.front() == 4);
    std::println("C++23 {} {} {} {} {}", a, *out, sum, data[5], s);
}
