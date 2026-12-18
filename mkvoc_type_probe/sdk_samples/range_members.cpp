// Syntax-only consumers. Instantiate range adaptors and iterator/sentinel pairs.
#ifndef KWON_SDK_PREAMBLE
#include <algorithm>
#include <array>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <flat_set>
#include <flat_map>
#include <forward_list>
#include <functional>
#include <iterator>
#include <list>
#include <mdspan>
#include <ranges>
#include <regex>
#include <sstream>
#include <span>
#include <utility>
#include <vector>
using KwonElement = int;
using KwonChar = char;
#endif

namespace kwon_sdk {
using T = KwonElement;
using C = KwonChar;

void instantiate(std::vector<T>& v, std::list<T>& nodes, std::basic_istream<C>& in) {
    auto read = std::views::istream<T>(in);
    for (auto n : read) v.push_back(n);
    auto reversed = std::ranges::subrange(v.rbegin(), v.rend());
    auto restore = std::views::reverse(reversed);
    (void) restore.begin();
    std::span<T> values(v);
    (void) std::views::as_const(values);
    std::forward_list<T> dest;
    *std::front_inserter(dest) = T{};
    *std::inserter(nodes, nodes.begin()) = T{};
    auto zipped = std::views::zip_transform(std::plus<T>{}, v, v);
    if (!v.empty()) {
        auto i = zipped.begin();
        (void) *i;
        (void) i[0];
        (void) *std::ranges::rbegin(zipped);
        (void) std::ranges::iter_move(i);
    }
    std::ranges::reverse(nodes);
    std::ranges::copy(nodes, std::back_inserter(v));
    std::ranges::copy(nodes | std::views::reverse, std::back_inserter(v));
    (void) std::ranges::fold_left(v, T{}, std::plus<>{});
    (void) std::ranges::fold_left_first(v, std::plus<>{});
    (void) std::ranges::fold_right(v, T{}, std::plus<>{});
    (void) std::ranges::fold_right_last(v, std::plus<>{});
    (void) std::ranges::contains_subrange(nodes, v);
    (void) std::ranges::search(v, nodes);
    (void) std::ranges::minmax(v);
    if (!v.empty()) (void) std::minmax_element(v.begin(), v.end());
}

void instantiate(std::flat_set<T>& s, std::flat_multiset<T>& ms,
                 std::flat_map<T, T>& m, std::flat_multimap<T, T>& mm) {
    const auto& ref = s;
    (void) ref.rbegin();
    (void) ref.rend();
    s.emplace_hint(s.begin(), T{});
    const std::array<T, 2> keys{1, 2};
    s.insert_range(std::sorted_unique, keys);
    ms.insert_range(std::sorted_equivalent, keys);
    std::flat_set<T> copy(s);
    copy = std::move(s);
    m.emplace_hint(m.end(), T{}, T{});
    mm.emplace_hint(mm.end(), T{}, T{});
    mm.insert(std::pair<T,T>{});
    if (m.size() > 1) (void) (m.begin() + 1);
    if (mm.size() > 1) (void) (mm.cbegin() + 1);
}

void instantiate(T* p, std::size_t n) {
    using Shape = std::dextents<std::size_t, 2>;
    Shape dims(n, n);
    std::layout_left::mapping<Shape> left(dims);
    std::layout_right::mapping<Shape> right(dims);
    std::layout_stride::mapping<Shape> a(left);
    std::layout_stride::mapping<Shape> b(right);
    (void) (a == left);
    (void) (right == b);
    (void) (left == left);
    (void) (right == right);
    std::mdspan<T, Shape, std::layout_stride> view(p, a);
    std::mdspan<const T, Shape, std::layout_stride> other(view);
    (void) other.extents();
    (void) other.stride(1);
    using namespace std::chrono;
    (void) round<milliseconds>(nanoseconds(n));
    (void) (milliseconds(n) < microseconds(n));
}

void instantiate(std::basic_string<C> pattern, const std::filesystem::path& file) {
    std::basic_filebuf<C> fb;
    (void) fb.open(file, std::ios::in);
    std::basic_regex<C> re(pattern, std::regex_constants::icase);
    (void) std::regex_match(pattern.c_str(), re);
    (void) std::regex_search(pattern.c_str(), re);
    auto first = pattern.data();
    auto last = first + pattern.size();
    auto search = std::boyer_moore_searcher(first, last);
    (void) search(first, last);
    (void) std::boyer_moore_horspool_searcher(first, last)(first, last);
}
}
