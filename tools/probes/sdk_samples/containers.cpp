// Compile-only. The analysis driver supplies a preamble for alternate types.
#ifndef KWON_SDK_PREAMBLE
#include <algorithm>
#include <array>
#include <deque>
#include <expected>
#include <flat_map>
#include <flat_set>
#include <forward_list>
#include <list>
#include <map>
#include <mdspan>
#include <memory>
#include <optional>
#include <ranges>
#include <set>
#include <span>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <variant>
#include <vector>
using KwonElement = int;
using KwonChar = char;
#endif

namespace kwon_sdk {
template<class Container>
void inspect(Container& values) {
    using V = typename Container::value_type;
    Container other{values};
    other = values;
    other.swap(values);
    (void)values.empty();
    if constexpr (requires { values.size(); }) (void)values.size();
    if constexpr (requires { values.max_size(); }) (void)values.max_size();
    if constexpr (requires { values.reserve(8); }) values.reserve(8);
    if constexpr (requires { values.resize(3); }) values.resize(3);
    if constexpr (requires { values.capacity(); }) (void)values.capacity();
    if constexpr (requires { values.shrink_to_fit(); }) values.shrink_to_fit();
    if constexpr (requires { values.push_back(V{}); }) values.push_back(V{});
    if constexpr (requires { values.push_front(V{}); }) values.push_front(V{});
    if constexpr (requires { values.emplace_back(); }) values.emplace_back();
    if constexpr (requires { values.emplace_front(); }) values.emplace_front();
    if constexpr (requires { values.insert(V{}); }) values.insert(V{});
    if constexpr (requires { values.insert(values.begin(), V{}); }) values.insert(values.begin(), V{});
    if constexpr (requires { values.insert_after(values.before_begin(), V{}); })
        values.insert_after(values.before_begin(), V{});
    if constexpr (requires { values.assign(4, V{}); }) values.assign(4, V{});
    if constexpr (requires { values.find(0); }) (void)values.find(0);
    if constexpr (requires { values.count(0); }) (void)values.count(0);
    if constexpr (requires { values.contains(0); }) (void)values.contains(0);
    if constexpr (requires { values.lower_bound(0); }) (void)values.lower_bound(0);
    if constexpr (requires { values.upper_bound(0); }) (void)values.upper_bound(0);
    if constexpr (requires { values.rehash(32); }) values.rehash(32);
    if constexpr (requires { values.sort(); }) values.sort();
    if constexpr (requires { values.reverse(); }) values.reverse();
    if constexpr (requires { values.data(); }) (void)values.data();
    if (!values.empty()) {
        auto it = values.begin();
        (void)*it;
        ++it;
        (void)(it == values.end());
        if constexpr (requires { values.front(); }) (void)values.front();
        if constexpr (requires { values.back(); }) (void)values.back();
        if constexpr (requires { values.at(0); }) (void)values.at(0);
        if constexpr (requires { values.erase(values.begin()); }) values.erase(values.begin());
        if constexpr (requires { values.erase_after(values.before_begin()); })
            values.erase_after(values.before_begin());
    }
    if constexpr (requires { values.clear(); }) values.clear();
}

template<class T>
void exercise() {
    std::vector<T> vec{T{1}, T{2}, T{3}};
    std::deque<T> deque;
    std::list<T> list;
    std::forward_list<T> forward;
    std::set<T> set;
    std::map<T, T> map;
    std::multimap<T, T> multi;
    std::unordered_map<T, T> hash;
    std::unordered_set<T> keys;
    std::flat_map<T, T> flat;
    std::flat_set<T> sorted;
    std::array<T, 5> array{};
    inspect(vec);
    inspect(deque);
    inspect(list);
    inspect(forward);
    inspect(set);
    inspect(map);
    inspect(multi);
    inspect(hash);
    inspect(keys);
    inspect(flat);
    inspect(sorted);
    inspect(array);
    auto filtered = array | std::views::filter([](T n) { return n != 0; })
        | std::views::transform([](T n) { return static_cast<T>(n + 1); });
    auto copy = std::ranges::to<std::vector<T>>(filtered);
    std::ranges::sort(copy);
    std::ranges::reverse(copy);
    std::expected<T, int> value{T{5}};
    (void)value.transform([](T n) { return n + 3; }).value_or(0);
    std::optional<T> maybe{T{2}};
    (void)maybe.value_or(T{});
    std::variant<T, std::string> variant{T{}};
    (void)std::get<0>(variant);
    auto shared = std::make_shared<T>(T{});
    std::weak_ptr<T> weak{shared};
    (void)weak.lock();
    auto ptr = std::make_unique<T>(T{});
    (void)*ptr;
    std::span<T> view{array};
    (void)view.first(2);
    std::mdspan matrix{array.data(), 1, 5};
    (void)matrix[0, 1];
}

void instantiate() {
    exercise<KwonElement>();
    std::basic_string<KwonChar> text;
    inspect(text);
}
} // namespace kwon_sdk
