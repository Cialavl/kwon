// Compile-only coverage of library families and concrete policy bindings.
#ifndef KWON_SDK_PREAMBLE
#include <algorithm>
#include <chrono>
#include <complex>
#include <execution>
#include <flat_map>
#include <flat_set>
#include <format>
#include <forward_list>
#include <functional>
#include <iomanip>
#include <list>
#include <map>
#include <mdspan>
#include <numeric>
#include <optional>
#include <random>
#include <ranges>
#include <set>
#include <sstream>
#include <string>
#include <tuple>
#include <unordered_map>
#include <unordered_set>
#include <variant>
#include <vector>
using KwonElement = int;
using KwonChar = char;
#endif

namespace kwon_sdk {
template<class V>
void chains(V& left, V& right) {
    using T = typename V::value_type;
    left.assign({T{1},T{2},T{3}});
    right = left;
    left.sort();
    right.sort();
    left.merge(right);
    left.unique();
    left.reverse();
    left.remove(T{1});
    left.remove_if([](T n) { return n == T{2}; });
    left.push_front(T{});
    left.pop_front();
    left.resize(10);
    if constexpr (requires { left.before_begin(); }) {
        auto it = left.before_begin();
        left.emplace_after(it, T{});
        left.erase_after(it);
        right.splice_after(right.before_begin(), left);
    } else {
        left.push_back(left.front());
        left.pop_back();
        right.splice(right.end(), left);
        for (auto it = right.rbegin(); it != right.rend(); ++it) (void)*it;
    }
    for (auto v : right) (void)v;
    left.swap(right);
    left.clear();
}

template<class A>
void associative(A& a) {
    using V = typename A::value_type;
    using K = typename A::key_type;
    A b = a;
    b.insert(V{});
    b.insert(b.cbegin(), V{});
    b.emplace_hint(b.end(), V{});
    b.insert_range(a);
    (void)(a == b);
    if constexpr (requires { a <=> b; }) (void)(a <=> b);
    if constexpr (requires { a.keys(); }) {
        (void)b.keys().size();
        (void)b.values().size();
    }
    if constexpr (requires { b[K{}]; }) {
        b[K{}] = {};
        (void)b.at(K{});
        b.try_emplace(K{});
        b.insert_or_assign(K{},K{});
    }
    (void)b.count(K{});
    (void)b.find(K{});
    (void)b.contains(K{});
    (void)b.equal_range(K{});
    if constexpr (requires { b.rehash(32); }) {
        b.reserve(64);
        b.rehash(32);
        (void)b.bucket_size(0);
        (void)b.load_factor();
        b.max_load_factor(1.0f);
    } else {
        (void)b.lower_bound(K{});
        (void)b.upper_bound(K{});
    }
    for (auto&& v : b) (void)v;
    b.erase(K{});
    a.swap(b);
    a.erase(a.begin(),a.end());
    if constexpr (requires { a.extract(); }) {
        auto pieces = std::move(b).extract();
        if constexpr (requires { pieces.keys; })
            b.replace(std::move(pieces.keys),std::move(pieces.values));
        else b.replace(std::move(pieces));
    }
}

template<class T>
void calendar() {
    using namespace std::chrono;
    const auto d = year(2025)/month(1)/day(2);
    auto stamp = sys_time<duration<T,std::milli>>(duration<T,std::milli>(1));
    (void)floor<days>(stamp);
    (void)ceil<seconds>(stamp);
    auto delta = stamp.time_since_epoch();
    (void)duration_cast<microseconds>(delta);
    (void)hh_mm_ss{delta};
    (void)std::format("{} {} {} {} {}", d.year(),d.month(),d.day(),d,weekday(sys_days(d)));
    (void)std::format("{} {} {}", d.year()/d.month(), d.year()/d.month()/last,delta);
    std::istringstream input("2025-01-02 11:59:59");
    input >> parse("%F %T",stamp);
    std::ostringstream output;
    output << d << delta;
}

template<class F>
void complex_numbers() {
    std::complex<F> z{F(1),F(2)}, y;
    z += y;
    z -= F(1);
    z *= z;
    z /= F(2);
    (void)(z == y);
    (void)std::abs(z);
    (void)std::norm(z);
    (void)std::arg(z);
    (void)std::conj(z);
    (void)std::proj(z);
    (void)std::sqrt(z);
    (void)std::exp(z);
    (void)std::sin(z);
    (void)std::atanh(z);
    (void)std::pow(z,z);
    std::stringstream stream;
    stream << z;
    stream >> y;
}

template<class T>
void distributions() {
    std::mt19937 engine;
    std::uniform_int_distribution<T> uniform;
    std::binomial_distribution<T> binomial(20,0.25);
    std::geometric_distribution<T> geometric;
    std::poisson_distribution<T> poisson;
    std::discrete_distribution<T> discrete{1,3,2};
    (void)uniform(engine);
    (void)binomial(engine);
    (void)geometric(engine);
    (void)poisson(engine);
    (void)discrete(engine);
}

template<class C>
void strings() {
    using S = std::basic_string<C>;
    const S right(9,C('y'));
    S left(12,C('x'));
    left.append(right);
    left.append(right,2,3);
    left.assign(right,0,3);
    left.insert(2,right,1,3);
    left.insert(left.cbegin(),4,C{});
    left.erase(1,2);
    left.replace(0,2,right,0,4);
    left.replace(left.begin(),left.end(),right);
    left.reserve(128);
    left.resize(24);
    left.shrink_to_fit();
    (void)left.substr(1,4);
    (void)left.at(2);
    (void)left.compare(0,3,right,1,2);
    (void)left.starts_with(right);
    (void)left.ends_with(right);
    (void)left.contains(right);
    (void)left.find_first_not_of(right);
    (void)left.find_last_not_of(right);
    (void)left.rfind(right);
    left = left+right;
    left += right;
    std::erase(left,C{});
    left.clear();
    std::optional<S> a(left), b(right);
    b = a;
    a.swap(b);
    (void)(a<=>b);
    (void)a.value_or(right);
    (void)a.transform([](const auto& s) { return s.size(); });
    (void)b.and_then([](const auto& s) { return std::optional{s}; });
    (void)std::move(a).or_else([] { return std::optional<S>{}; });
}

template<class Layout>
void grid(int* data) {
    using E = std::dextents<size_t,3>;
    std::mdspan<int,E,Layout> m(data,2,3,4);
    auto ext = m.extents();
    E other{std::array<size_t,3>{2,3,4}};
    (void)(other == ext);
    (void)m.mapping().required_span_size();
    (void)m.mapping().is_exhaustive();
    (void)m.mapping().is_unique();
    (void)m.mapping().is_strided();
    (void)m.empty();
    (void)m.size();
    (void)m.stride(1);
    (void)m.extent(2);
    m[1,1,1] = 3;
    std::layout_stride::mapping<E> s(m.mapping());
    (void)s.required_span_size();
    (void)s.strides();
    (void)(s==m.mapping());
}

void instantiate() {
    using T = KwonElement;
    std::forward_list<T> forward1, forward2;
    std::list<T> list1,list2;
    chains(forward1,forward2);
    chains(list1,list2);
    std::flat_map<T,T> fm;
    std::flat_multimap<T,T> fmm;
    std::flat_set<T> fs;
    std::flat_multiset<T> fss;
    associative(fm);
    associative(fmm);
    associative(fs);
    associative(fss);
    std::map<T,T> map;
    std::multiset<T> set;
    std::unordered_multimap<T,T> multi;
    std::unordered_set<T> hash;
    associative(map);
    associative(set);
    associative(multi);
    associative(hash);
    std::vector<int> data(128);
    grid<std::layout_left>(data.data());
    grid<std::layout_right>(data.data());
    complex_numbers<float>();
    complex_numbers<double>();
    complex_numbers<long double>();
    distributions<short>();
    distributions<unsigned short>();
    distributions<int>();
    distributions<unsigned int>();
    distributions<long>();
    distributions<unsigned long>();
    distributions<long long>();
    distributions<unsigned long long>();
    calendar<long long>();
    strings<KwonChar>();
    using Pair = std::tuple<T,T,std::basic_string<KwonChar>>;
    Pair first{}, second{};
    second = first;
    first.swap(second);
    (void)(first<=>second);
    (void)std::tuple_cat(first,second);
    (void)std::apply([](auto&&... args) { return sizeof...(args); },first);
    std::variant<T,Pair> v{first}, w{};
    w.swap(v);
    w = v;
    (void)(w == v);
    w.emplace<0>(T{});
    std::function<T(T)> fn = [](T value){return value;};
    std::function<T(T)> other(fn);
    fn.swap(other);
    (void)other(T{});
    std::move_only_function<T(T)> move(std::move(fn));
    (void)move(T{});
}
}
