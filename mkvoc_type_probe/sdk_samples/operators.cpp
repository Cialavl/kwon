// Type propagation through operators, forwarding and policy types. Compile only.
#ifndef KWON_SDK_PREAMBLE
#include <algorithm>
#include <chrono>
#include <functional>
#include <iomanip>
#include <iterator>
#include <memory>
#include <mutex>
#include <ranges>
#include <shared_mutex>
#include <sstream>
#include <string>
#include <tuple>
#include <vector>
using KwonElement = int;
using KwonChar = char;
#endif

namespace kwon_sdk {
template<class T>
void tuple_assign() {
    T a{}, b{};
    auto dest = std::tie(a,b);
    const auto refs = dest;
    std::tuple<short,int> src{};
    std::tuple<T,T> values{};
    std::pair<short,int> pair{};
    std::tuple<T&,T&> same(a,b);
    refs = same;
    refs = std::move(same);
    refs = src;
    refs = std::move(src);
    refs = pair;
    refs = std::move(pair);
    dest = src;
    dest = std::move(src);
    dest = pair;
    dest = std::move(pair);
    dest = std::move(same);
    std::tuple<T,T> copy(values);
    copy = std::move(values);
    copy = std::move(src);
    copy = pair;
    copy = std::move(pair);
    refs.swap(dest);
    dest.swap(same);
}

template<class C>
void quotes() {
    using Str = std::basic_string<C>;
    Str value(3,C('x'));
    std::basic_stringstream<C> io;
    io << std::setw(12) << std::quoted(value);
    io << std::quoted(value.c_str());
    io << std::quoted(std::basic_string_view<C>(value));
    io >> std::quoted(value);
    std::tm t{};
    C fmt[]{C('%'),C('Y'),C{}};
    io << std::put_time(&t,fmt);
    io >> std::get_time(&t,fmt);
    io << std::put_money(1.0L);
    io >> std::get_money(value);
}

template<class L>
void lock_owner(L& lock) {
    using Guard = std::unique_lock<L>;
    using namespace std::chrono;
    Guard delayed(lock,std::defer_lock);
    delayed.lock();
    delayed.unlock();
    if (delayed.try_lock()) delayed.unlock();
    if (delayed.try_lock_for(milliseconds{1})) delayed.unlock();
    if (delayed.try_lock_until(steady_clock::now())) delayed.unlock();
    { Guard first(lock,std::try_to_lock); }
    { Guard second(lock,milliseconds{1}); }
    { Guard third(lock,steady_clock::now()); }
}

template<class T>
void find_pattern() {
    std::vector<T> input(100), pattern(4);
    std::boyer_moore_searcher bm(pattern.begin(),pattern.end());
    std::boyer_moore_horspool_searcher bmh(pattern.begin(),pattern.end());
    auto copy = bm;
    auto other = bmh;
    copy = bm;
    other = bmh;
    (void)std::search(input.begin(),input.end(),copy);
    (void)std::search(input.begin(),input.end(),other);
}

template<class V>
void access(V& v) {
    const V& r = v;
    (void)std::begin(v);
    (void)std::end(v);
    (void)std::begin(r);
    (void)std::end(r);
    (void)std::rbegin(r);
    (void)std::rend(r);
    (void)std::rbegin(v);
    (void)std::rend(v);
    (void)std::data(r);
    (void)std::data(v);
    (void)std::size(v);
    (void)std::ssize(v);
    (void)std::empty(v);
    (void)std::ranges::data(v);
    (void)std::ranges::size(v);
}

template<class T>
struct Shared : std::enable_shared_from_this<Shared<T>> { T value{}; };

template<class T>
void pointers() {
    auto p = std::make_shared<Shared<T>>();
    auto q = p->shared_from_this();
    (void)p->weak_from_this();
    auto array = std::make_shared<T[]>(6);
    auto same = std::make_shared<T[6]>();
    auto overwrite = std::make_shared_for_overwrite<T[]>(4);
    auto other = std::make_shared_for_overwrite<T[4]>();
    std::unique_ptr<T> ptr;
    { auto handle = std::out_ptr(ptr); (void)static_cast<T**>(handle); }
    { auto handle = std::inout_ptr(ptr); (void)static_cast<T**>(handle); }
}

void instantiate() {
    using T = KwonElement;
    tuple_assign<T>();
    quotes<KwonChar>();
    std::timed_mutex a,b,c;
    lock_owner(a);
    std::shared_timed_mutex d;
    lock_owner(d);
    { std::scoped_lock guard(a,b,c); }
    if (std::try_lock(a,b,c)==-1) { a.unlock(); b.unlock(); c.unlock(); }
    find_pattern<char>();
    find_pattern<unsigned>();
    std::vector<T> vec(20);
    access(vec);
    auto f = [](int n) { return n+1; };
    std::function<int(int)> fn(f), next(fn);
    next = std::ref(f);
    next = std::move(fn);
    (void)next.target_type();
    (void)next.target<decltype(f)>();
    next = nullptr;
    std::move_only_function<int(int)> first(f), second;
    second = std::move(first);
    first = f;
    first.swap(second);
    first = nullptr;
    pointers<T>();
    std::vector<bool> flags(128), right(128), out(128);
    std::transform(flags.begin(),flags.end(),right.begin(),out.begin(),std::logical_and<bool>{});
    std::transform(flags.begin(),flags.end(),right.begin(),out.begin(),std::logical_or<bool>{});
    (void)std::any_of(flags.begin(),flags.end(),std::identity{});
    (void)std::all_of(flags.begin(),flags.end(),std::identity{});
    (void)std::none_of(flags.begin(),flags.end(),std::identity{});
}
}
