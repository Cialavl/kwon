// Instantiate member paths that depend on the policies of another template.
#ifndef KWON_SDK_PREAMBLE
#include <algorithm>
#include <array>
#include <chrono>
#include <expected>
#include <flat_map>
#include <flat_set>
#include <functional>
#include <memory>
#include <random>
#include <ranges>
#include <sstream>
#include <string>
#include <string_view>
#include <tuple>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>
using KwonElement = int;
using KwonChar = char;
#endif

namespace kwon_sdk {
template<class C>
void search_strings() {
    std::basic_string<C> s(10,C('a'));
    std::basic_string_view<C> text{s};
    C x = s.front();
    (void)text.find(x);
    (void)text.rfind(x);
    (void)text.find_first_of(text);
    (void)text.find_last_of(text);
    (void)text.find_first_not_of(x);
    (void)text.find_last_not_of(x);
    (void)text.find_first_not_of(text);
    (void)text.find_last_not_of(text);
    (void)text.starts_with(x);
    (void)text.ends_with(x);
    (void)text.contains(x);
    (void)std::ranges::data(s);
}

template<class G>
void random_source() {
    std::seed_seq seq{1,2,3,4};
    G a(seq), b(123u);
    a.seed();
    b.seed(321u);
    a.seed(seq);
    b.discard(15);
    (void)a();
    (void)(a==b);
    std::stringstream store;
    store << a;
    store >> b;
}

template<class T>
void overloads() {
    std::vector<std::pair<T,T>> pairs{{1,2},{1,3}};
    std::flat_map<T,T,std::less<>> m;
    m.insert_range(pairs);
    m.insert(std::sorted_unique,pairs.begin(),pairs.begin());
    m.insert_or_assign(m.begin(),short{1},T{});
    m[short{2}] = 7;
    m.insert_or_assign(short{2},T{});
    m.try_emplace(m.end(),short{3},T{});
    auto values = std::move(m).extract();
    m.replace(std::move(values.keys),std::move(values.values));
    std::flat_multimap<T,T> mm;
    mm.insert_range(pairs);
    mm.insert(std::sorted_equivalent,pairs.begin(),pairs.begin());
    std::flat_set<T> se;
    se.insert_range(std::views::iota(1,5));
    std::flat_multiset<T> multi;
    multi.insert_range(std::views::iota(1,5));
    std::unordered_map<T,T> a,b;
    a.emplace_hint(a.end(),1,2);
    a.insert(b.extract(T{3}));
    b.insert(b.end(),a.extract(T{1}));
    a.merge(b);
    std::unordered_multiset<T> u,v;
    u.insert(v.extract(T{1}));
    v.insert(v.end(),u.extract(T{0}));
    u.merge(v);
    std::tuple<T,short> t;
    std::tuple<int,double> other;
    t = other;
    t = std::move(other);
    auto const& ref = t;
    (void)std::get<T>(t);
    (void)std::get<T>(ref);
    (void)std::get<short>(std::move(t));
    (void)std::get<short>(std::move(ref));
    using Pair = std::pair<T,long>;
    std::allocator<Pair> alloc;
    (void)std::uses_allocator_construction_args<Pair>(alloc);
    (void)std::uses_allocator_construction_args<Pair>(alloc,1,2);
    (void)std::uses_allocator_construction_args<Pair>(alloc,Pair{});
}

template<class T, class E>
void monads(E&& item) {
    (void)std::forward<E>(item).and_then([](auto&&...){return std::expected<int,int>(2);});
    (void)std::forward<E>(item).or_else([](int){return std::expected<T,long>();});
    (void)std::forward<E>(item).transform([](auto&&...){return 4;});
    (void)std::forward<E>(item).transform_error([](int){return 4;});
}

template<class T>
void qualify() {
    std::expected<T,int> item;
    const auto& ref = item;
    monads<T>(item);
    monads<T>(ref);
    monads<T>(std::move(item));
    monads<T>(std::move(ref));
}

template<class T>
void views() {
    std::vector<T> v(20);
    auto r = std::ranges::subrange(v.rbegin(),v.rend()) | std::views::reverse;
    (void)r.begin();
    auto split = std::views::lazy_split(v,T{1});
    auto pos = split.begin();
    (void)(*pos).begin();
    (void)(++pos == split.end());
    auto slide = std::views::slide(v,2);
    auto first = slide.begin();
    (void)*first;
    (void)++first;
    auto repeat = std::views::repeat(T{}) | std::views::take(20);
    (void)*repeat.begin();
}

void instantiate() {
    using T = KwonElement;
    search_strings<char>();
    search_strings<wchar_t>();
    search_strings<char16_t>();
    search_strings<char32_t>();
    random_source<std::discard_block_engine<std::minstd_rand,5,2>>();
    random_source<std::shuffle_order_engine<std::minstd_rand,16>>();
    random_source<std::independent_bits_engine<std::minstd_rand,20,unsigned>>();
    overloads<T>();
    qualify<T>();
    qualify<void>();
    views<T>();
    using namespace std::chrono;
    auto at = system_clock::now();
    (void)clock_cast<utc_clock>(at);
    (void)clock_cast<gps_clock>(at);
    (void)clock_cast<tai_clock>(at);
    zoned_time<system_clock::duration> here("UTC",at);
    zoned_time<system_clock::duration> there("UTC",here);
    (void)there.get_local_time();
}
}
