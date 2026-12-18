// Compile-only MSVC STL witnesses for f12-regression.json. Inspect the
// instantiated MemberExpr/DeclRefExpr, not just the containing primary.
#include <atomic>
#include <barrier>
#include <deque>
#include <flat_map>
#include <flat_set>
#include <map>
#include <memory>
#include <optional>
#include <safeint.h>
#include <stop_token>
#include <string>
#include <unordered_map>
#include <vector>

namespace kwon_stl_uses {
struct Plain { int n; };
struct Large { char bytes[24]; };

template<class T>
void optional_access(std::optional<T>& value) {
    value.emplace();
    value = T{};
    (void)value.value();
    (void)std::move(value).value_or(T{});
}

// A same-type scalar assignment can select optional's converting constructor.
template void optional_access(std::optional<Plain>&);
template void optional_access(std::optional<std::string>&);

template<class Sequence>
void flat_access(Sequence& keys, Sequence& values) {
    std::flat_map<int, int, std::less<int>, Sequence, Sequence> map(keys, values);
    (void)map.size();
    std::erase_if(map, [](auto) { return true; });
    std::flat_set<int, std::less<int>, Sequence> lhs(keys), rhs(values);
    (void)(lhs == rhs);
    (void)(lhs <=> rhs);
    lhs.insert(values.begin(), values.end());
}
template void flat_access(std::vector<int>&, std::vector<int>&);
template void flat_access(std::deque<int>&, std::deque<int>&);

template<class Map>
void insert(Map& values, std::pair<const int, int>* first,
            std::initializer_list<std::pair<const int, int>> list) {
    values.insert(first, first + 1);
    values.insert(list);
}

void associative(std::pair<const int, int>* first) {
    std::map<int, int> ordered(first, first + 1);
    std::multimap<int, int> repeated(first, first + 1);
    std::unordered_map<int, int> hashed(first, first + 1);
    std::unordered_multimap<int, int> multiple(first, first + 1);
    insert(ordered, first, {});
    insert(repeated, first, {});
    insert(hashed, first, {});
    insert(multiple, first, {});
}

template<class T>
void atomic_access(std::atomic<T>* p, T value) {
    std::atomic_store(p, value);
    std::atomic_store_explicit(p, value, std::memory_order_relaxed);
    (void)std::atomic_load(p);
    (void)std::atomic_exchange(p, value);
    std::atomic_compare_exchange_strong(p, &value, value);
}
template void atomic_access(std::atomic<char>*, char);
template void atomic_access(std::atomic<short>*, short);
template void atomic_access(std::atomic<int>*, int);
template void atomic_access(std::atomic<long long>*, long long);
template void atomic_access(std::atomic<Large>*, Large);

void volatile_access(volatile std::atomic<int>* p, int value,
                     volatile std::atomic<int*>& a, std::atomic<int*>& b) {
    std::atomic_store(p, value);
    (void)std::atomic_load_explicit(p, std::memory_order_acquire);
    (void)std::atomic_exchange_explicit(p, value, std::memory_order_relaxed);
    std::atomic_compare_exchange_strong(p, &value, value);
    a.fetch_sub(1);
    b.fetch_sub(1);
    ++a;
    ++b;
}

template<class P>
void smart(std::atomic<P>& a, P desired) {
    a.store(desired);
    (void)a.load();
    (void)a.exchange(desired);
    a.compare_exchange_strong(desired, P{});
}
template void smart(std::atomic<std::shared_ptr<int>>&, std::shared_ptr<int>);
template void smart(std::atomic<std::weak_ptr<int>>&, std::weak_ptr<int>);

void states(std::_Stop_state& s, std::barrier<>& gate) {
    (void)s._Stop_sources.load();
    (void)s._Current_callback.load(std::memory_order_acquire);
    s._Current_callback.wait(nullptr, std::memory_order_acquire);
    (void)gate.arrive();
    gate.arrive_and_drop();
    gate.arrive_and_wait();
}

struct Empty {};
template<class T>
void pair_access(std::_Compressed_pair<T, int>& p) {
    (void)p._Get_first();
    (void)std::as_const(p)._Get_first();
}
template void pair_access(std::_Compressed_pair<Empty, int>&);
template void pair_access(std::_Compressed_pair<Plain, int>&);

void policies(unsigned long long a, unsigned long long b) {
    using namespace msl::utilities;
    unsigned long long result{};
    (void)SafeMultiply(a, b, result);
    (void)SafeAdd(a, b, result);
    (void)SafeDivide(a, b, result);
    SafeInt<unsigned long long> value(a);
    value *= b;
    value += b;
    value /= b;
}

template<class T>
void copy(T* dst, const T* src) {
    (void)std::char_traits<T>::copy(dst, src, 1);
}
template void copy(char*, const char*);
template void copy(wchar_t*, const wchar_t*);
template void copy(char16_t*, const char16_t*);
} // namespace kwon_stl_uses
