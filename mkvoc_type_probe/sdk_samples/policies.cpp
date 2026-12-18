// Translation-unit probes only. No scheduler, code from the SDK or application runs.
#ifndef KWON_SDK_PREAMBLE
#include <algorithm>
#include <chrono>
#include <execution>
#include <format>
#include <functional>
#include <list>
#include <mdspan>
#include <numeric>
#include <random>
#include <ranges>
#include <sstream>
#include <string>
#include <vector>
#include <ppltasks.h>
using KwonElement = int;
using KwonChar = char;
#endif

namespace kwon_sdk {
template<class Policy, class T>
void algorithms(Policy p, std::vector<T>& numbers) {
    auto first = numbers.begin(), last = numbers.end();
    auto middle = first + numbers.size()/2;
    std::vector<T> output(2*numbers.size());
    auto out = output.begin();
    auto even = [](T x) { return x % 2 == 0; };
    auto transform = [](T x) { return T(x*x); };
    (void)std::all_of(p,first,last,even);
    (void)std::none_of(p,first,last,even);
    (void)std::any_of(p,first,last,even);
    (void)std::find(p,first,last,T{});
    (void)std::find_if_not(p,first,last,even);
    (void)std::find_end(p,first,last,first,middle);
    (void)std::find_first_of(p,first,last,first,middle);
    (void)std::adjacent_find(p,first,last);
    (void)std::search_n(p,first,last,3,T{});
    (void)std::count(p,first,last,T{});
    (void)std::equal(p,first,last,out);
    (void)std::lexicographical_compare(p,first,last,first,middle);
    (void)std::is_sorted_until(p,first,last);
    (void)std::is_heap_until(p,first,last);
    (void)std::min_element(p,first,last);
    (void)std::max_element(p,first,last);
    std::copy(p,first,last,out);
    std::copy_n(p,first,numbers.size(),out);
    std::move(p,first,last,out);
    std::transform(p,first,last,first,out,std::plus<T>{});
    std::for_each_n(p,first,numbers.size(),[](T& item) { ++item; });
    std::fill(p,first,last,T{1});
    std::fill_n(p,first,numbers.size(),T{});
    std::generate(p,first,last,[] { return T{2}; });
    std::generate_n(p,first,numbers.size(),[] { return T{1}; });
    std::replace(p,first,last,T{},T{1});
    std::replace_if(p,first,last,even,T{});
    std::replace_copy_if(p,first,last,out,even,T{});
    (void)std::remove_if(p,first,last,even);
    std::remove_copy_if(p,first,last,out,even);
    std::unique_copy(p,first,last,out);
    std::partition(p,first,last,even);
    std::partition_copy(p,first,last,out,out+numbers.size(),even);
    std::reverse_copy(p,first,last,out);
    std::rotate_copy(p,first,middle,last,out);
    std::swap_ranges(p,first,last,out);
    std::partial_sort(p,first,middle,last);
    std::nth_element(p,first,middle,last);
    std::sort(p,first,last);
    std::inplace_merge(p,first,middle,last);
    (void)std::includes(p,first,last,first,middle);
    std::set_difference(p,first,last,first,middle,out);
    std::set_intersection(p,first,last,first,middle,out);
    std::set_union(p,first,last,first,middle,out);
    std::set_symmetric_difference(p,first,last,first,middle,out);
    std::adjacent_difference(p,first,last,out);
    (void)std::transform_reduce(p,first,last,T{},std::plus<T>{},transform);
    (void)std::transform_reduce(p,first,last,first,T{});
    std::transform_inclusive_scan(p,first,last,out,std::plus<T>{},transform);
    std::transform_exclusive_scan(p,first,last,out,T{},std::plus<T>{},transform);
}

template<class D>
void format_date(D date) {
    std::ostringstream out;
    out << date;
    (void)std::format("{}",date);
    (void)std::format(L"{}",date);
}

template<class Engine>
void seeded(std::seed_seq& seed) {
    Engine first(seed), other;
    other.seed(seed);
    first.discard(5);
    (void)first();
    std::stringstream stream;
    stream << first;
    stream >> other;
    (void)(first == other);
    (void)std::generate_canonical<double,53>(first);
}

void instantiate() {
    using T = KwonElement;
    std::vector<T> values(64);
    algorithms(std::execution::par,values);
    std::seed_seq seed{1,2,3,4};
    seeded<std::ranlux24>(seed);
    seeded<std::ranlux48>(seed);
    seeded<std::minstd_rand>(seed);
    seeded<std::mt19937_64>(seed);
    seeded<std::knuth_b>(seed);
    namespace ch = std::chrono;
    ch::year year{2026};
    auto month = ch::January;
    auto day = ch::day{3};
    auto weekday = ch::Friday;
    format_date(month/day);
    format_date(month/ch::last);
    format_date(month/weekday[1]);
    format_date(month/weekday[ch::last]);
    format_date(year/month/weekday[1]);
    format_date(year/month/weekday[ch::last]);
    format_date(ch::hh_mm_ss{ch::milliseconds(12)});
    format_date(ch::sys_seconds{});
    format_date(ch::local_seconds{});
    format_date(ch::utc_seconds{});
    format_date(ch::tai_seconds{});
    format_date(ch::gps_seconds{});
    ch::zoned_time zone("UTC",ch::sys_seconds{});
    (void)zone.get_info();
    (void)zone.get_local_time();
    format_date(zone);
    using E = std::dextents<size_t,2>;
    std::layout_stride::mapping<E> layout(E{8,8},std::array<size_t,2>{8,1});
    std::mdspan<T,E,std::layout_stride> view(values.data(),layout);
    (void)view[0,1];
    (void)view.size();
    (void)view.empty();
    (void)view.is_exhaustive();
    (void)view.mapping().required_span_size();
    (void)view.mapping().strides();
    (void)(layout == std::layout_right::mapping<E>{E{8,8}});
    std::list<T> chain(values.begin(),values.end());
    auto cut = chain.begin();
    ++cut;
    chain.splice(chain.end(),chain,chain.begin(),cut);
    chain.erase(chain.begin());
    chain.emplace_front(T{});
    chain.resize(16,T{1});
    chain.assign(values.begin(),values.end());
    chain.insert_range(chain.begin(),values);
    chain.append_range(values);
    chain.prepend_range(values);
    auto transform = [](T x) { return T(x+1); };
    auto items = values | std::views::transform(transform) | std::views::reverse;
    auto it = items.begin();
    ++it;
    --it;
    (void)*it;
    (void)it.base();
    for (auto x : std::views::adjacent<3>(values)) (void)x;
    for (auto x : std::views::cartesian_product(values,values)) (void)x;
    for (auto x : values | std::views::chunk_by(std::less<T>{})) (void)x;
    for (auto x : values | std::views::lazy_split(T{})) (void)x;
    auto groups = std::vector<std::vector<T>>{values,values};
    for (auto x : groups | std::views::join_with(T{})) (void)x;
    auto a = Concurrency::create_task([] { return T{}; });
    auto b = a.then(transform);
    auto both = a && b;
    (void)both.get();
    (void)(a || b).get();
    (void)b.is_done();
    (void)a.wait();
}
}
