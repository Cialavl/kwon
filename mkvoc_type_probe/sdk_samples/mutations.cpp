// Trigger alternate iterator and container paths with stateful allocators.
#ifndef KWON_SDK_PREAMBLE
#include <algorithm>
#include <array>
#include <atomic>
#include <deque>
#include <flat_map>
#include <flat_set>
#include <functional>
#include <generator>
#include <list>
#include <map>
#include <mdspan>
#include <memory_resource>
#include <mutex>
#include <optional>
#include <ranges>
#include <shared_mutex>
#include <sstream>
#include <string>
#include <syncstream>
#include <tuple>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <variant>
#include <vector>
using KwonElement = int;
using KwonChar = char;
#endif

// Explicit instantiation also enters allocator-dependent paths which the
// common always-equal allocator removes with if constexpr.
template class std::list<double,std::pmr::polymorphic_allocator<double>>;
template class std::vector<int,std::pmr::polymorphic_allocator<int>>;
template class std::basic_string<wchar_t,std::char_traits<wchar_t>,std::pmr::polymorphic_allocator<wchar_t>>;
template class std::layout_right::mapping<std::extents<unsigned,2,3,4>>;

namespace kwon_sdk {
template<class T>
std::generator<T> numbers() {
    co_yield T{1};
    std::vector<T> values{T{2},T{3}};
    co_yield std::ranges::elements_of(std::views::as_rvalue(values));
}

template<class T>
std::generator<T> series() {
    co_yield std::ranges::elements_of(numbers<T>());
}

template<class T>
void flat() {
    using C = std::deque<T>;
    using M = std::flat_map<T,T,std::less<T>,C,C>;
    using S = std::flat_set<T,std::less<T>,C>;
    M a(C{3,2,1},C{1,2,3});
    M b(std::move(a),std::allocator<T>());
    auto pos = b.begin();
    pos += 1;
    pos -= 1;
    (void)pos->second;
    M copy(std::move(b));
    auto items = std::move(copy).extract();
    b.replace(std::move(items.keys),std::move(items.values));
    std::erase_if(b,[](const auto& item){return item.first==1;});
    std::pair<T,T> values[]{{1,1},{2,2}};
    b.insert_range(values);
    std::flat_multimap<T,T> multi;
    multi.insert_range(values);
    std::erase_if(multi,[](const auto& item){return item.second==1;});
    S keys(C{3,2,1});
    S other(std::move(keys));
    keys = S(std::move(other),std::allocator<T>());
    keys.insert_range(C{1,2,3});
    keys.emplace_hint(keys.begin(),1);
    (void)keys.rbegin();
    (void)keys.rend();
    (void)std::as_const(keys).rbegin();
    (void)std::as_const(keys).rend();
    keys.replace(C{1,2,3});
    std::erase_if(keys,[](T v){return v==1;});
}

template<class T>
void policies() {
    std::pmr::unsynchronized_pool_resource r;
    std::pmr::map<T,T> m(&r);
    auto k = T{1};
    m.emplace(k,1);
    m.insert_or_assign(k,2);
    m.insert_or_assign(m.end(),T{2},3);
    m.try_emplace(m.begin(),k,3);
    m.try_emplace(m.end(),T{3},4);
    std::pmr::unordered_map<T,T> table(&r);
    table.try_emplace(T{6},1);
    table.reserve(14);
    table.emplace_hint(table.begin(),T{6},2);
    auto other = table;
    table = std::move(other);
    table.rehash(65);
    std::pmr::vector<T> v(&r);
    v.assign(23,T{3});
    v.insert(v.end(),16,T{0});
    v.shrink_to_fit();
    std::pmr::vector<T> w(v);
    w = std::move(v);
    std::pmr::list<T> seq(&r);
    seq.push_back(1);
    seq.remove(1);
    std::pmr::string str("hello",&r), copy;
    copy = std::move(str);
    std::pmr::string moved(std::move(copy),&r);
    moved.assign("abc").append("z");
    (void)std::ranges::data(moved);
    std::basic_syncbuf<char> buf;
    (void)buf.sputc('a');
}

template<class T>
void bit_ops() {
    T value{};
    std::atomic_ref<T> ref(value);
    (void)ref.fetch_and(1);
    (void)ref.fetch_or(1);
    (void)ref.fetch_xor(1);
    volatile std::atomic<T> bits{};
    (void)bits.fetch_and(1);
    (void)bits.fetch_or(1);
    (void)bits.fetch_xor(1);
}

template<class T>
void mapping() {
    T data[24]{};
    constexpr std::layout_right::mapping<std::extents<unsigned,2,3,4>> fixed;
    static_assert(fixed.stride(0)==12 && fixed.stride(1)==4);
    using Ext = std::dextents<size_t,3>;
    using Matrix = std::mdspan<T, Ext>;
    Ext shape(2,3,4);
    Matrix m(data,shape);
    static_assert(Matrix::is_always_unique());
    static_assert(Matrix::is_always_strided());
    static_assert(Matrix::is_always_exhaustive());
    std::layout_left::mapping<Ext> left(shape);
    auto right = m.mapping();
    std::layout_stride::mapping<Ext> strided(left);
    (void)left.stride(2);
    (void)right.stride(0);
    (void)strided.required_span_size();
    (void)strided.is_exhaustive();
    (void)(strided==right);
}

template<class T>
void paths() {
    mapping<T>();
    std::unordered_set<T> unique;
    unique.emplace(short{3});
    std::unordered_map<T,T> dict;
    dict.emplace(short{4},T{3});
    for (T v:series<T>()) (void)v;
    std::vector<T> seq(30);
    std::list<T> ls{1,2,3,4,5};
    auto subset = ls|std::views::slide(3);
    auto i = subset.begin();
    (void)*i++;
    (void)(i==subset.end());
    auto repeat = std::views::repeat(T{1},20);
    (void)(repeat|std::views::drop(2));
    (void)(repeat|std::views::take(2));
    auto as = std::views::lazy_split(seq,std::vector<T>{1,1});
    for (auto group:as) for (auto value:group) (void)value;
    auto paired = std::views::zip(seq,seq);
    auto ix = paired.begin();
    ix += 2;
    (void)*ix;
    auto prod = std::views::cartesian_product(seq,seq);
    auto first = prod.begin();
    ++first;
    first += 5;
    (void)(first-prod.begin());
    auto f = [](T t){return t;};
    std::function<T(T)> fn(f);
    (void)fn.template target<decltype(f)>();
    std::move_only_function<T(T)> mo(f);
    std::move_only_function<T(T)> moved(std::move(mo));
    (void)moved(1);
    const std::tuple<T,long double> items{};
    (void)std::get<0>(std::move(items));
    std::optional<T> opt;
    auto dest = opt;
    opt.swap(dest);
}

void instantiate() {
    flat<KwonElement>();
    paths<KwonElement>();
    policies<KwonElement>();
    std::shared_mutex lock;
    { std::scoped_lock guard(lock); }
    std::ostringstream os;
    std::osyncstream channel(os);
    channel << 42;
    channel.emit();
    std::variant<long,std::string> item;
    item.emplace<1>("text");
    std::string str("input");
    std::array<int,4> array{};
    (void)std::ranges::data(array);
    (void)std::ranges::data(std::as_const(array));
    (void)std::ranges::find(str,'a');
    (void)std::ranges::find(array,1);
    (void)std::ranges::find(std::as_const(array),2);
    (void)std::ranges::find(std::as_const(str),'a');
    bit_ops<unsigned char>();
    bit_ops<unsigned short>();
    bit_ops<unsigned>();
    bit_ops<unsigned long long>();
    str.insert(str.end(),str.cbegin(),str.cend());
    str.append(str.begin(),str.end());
    str.replace(str.cbegin(),str.cend(),str.begin(),str.end());
    for (auto part:str|std::views::lazy_split('x')) (void)part.begin();
    std::wstring text = L"sample";
    (void)std::ranges::find(text,L'a');
    (void)std::ranges::data(std::as_const(str));
    std::sort(str.begin(),str.end());
    std::atomic<unsigned long long> bits{};
    volatile std::atomic<unsigned long long> other{};
    std::atomic_fetch_and(&bits,1ull);
    std::atomic_fetch_or(&bits,2ull);
    std::atomic_fetch_xor_explicit(&bits,1ull,std::memory_order_relaxed);
    std::atomic_fetch_and(&other,1ull);
    std::atomic_fetch_or(&other,2ull);
    std::atomic_fetch_xor(&other,1ull);
}
} // namespace kwon_sdk
