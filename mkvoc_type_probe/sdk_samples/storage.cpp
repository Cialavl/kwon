// Compile only. Probe operation selection for owning atomics and hash policies.
#ifndef KWON_SDK_PREAMBLE
#include <atomic>
#include <functional>
#include <list>
#include <ranges>
#include <memory>
#include <sstream>
#include <vector>
#include <unordered_map>
#include <unordered_set>
using KwonElement = int;
using KwonChar = char;
#endif
namespace kwon_sdk {
template<size_t N>
struct Bytes { unsigned char payload[N]; };

template<class T>
void storage() {
    volatile std::atomic<T> cell{};
    T value{};
    cell.store(value);
    cell.store(value,std::memory_order_release);
    (void)cell.load();
    (void)cell.load(std::memory_order_acquire);
    (void)cell.exchange(value);
    (void)cell.exchange(value,std::memory_order_relaxed);
    (void)cell.compare_exchange_strong(value,T{});
    (void)cell.compare_exchange_strong(value,T{},std::memory_order_seq_cst);
    cell.wait(value);
    cell.notify_one();
    cell.notify_all();
}

struct Hash {
    size_t bias{};
    size_t operator()(int n) const { return std::hash<int>{}(n)+bias; }
};
struct Same {
    unsigned mask{~0u};
    bool operator()(int a,int b) const { return (a&mask)==(b&mask); }
};
template<class Container>
void observers() {
    const Container container;
    (void)container.hash_function();
    (void)container.key_eq();
}

template<class H, class P>
void policies() {
    observers<std::unordered_map<int,int,H,P>>();
    observers<std::unordered_multimap<int,int,H,P>>();
    observers<std::unordered_set<int,H,P>>();
    observers<std::unordered_multiset<int,H,P>>();
}

// basic_stringbuf stores raw character addresses internally. Allocation
// with a pointer wrapper exercises pointer_traits::pointer_to on release.
template<class T>
struct Address {
    using element_type = T;
    using value_type = T;
    using difference_type = std::ptrdiff_t;
    using iterator_category = std::random_access_iterator_tag;
    T* ptr{};
    Address() = default;
    Address(std::nullptr_t) {}
    explicit Address(T* p) : ptr(p) {}
    T* operator->() const { return ptr; }
    T& operator*() const { return *ptr; }
    explicit operator bool() const { return ptr!=nullptr; }
    T& operator[](difference_type n) const { return ptr[n]; }
    Address& operator++() { ++ptr; return *this; }
    Address operator++(int) { auto copy = *this; ++*this; return copy; }
    Address& operator--() { --ptr; return *this; }
    Address operator--(int) { auto copy = *this; --*this; return copy; }
    Address& operator+=(difference_type n) { ptr += n; return *this; }
    Address& operator-=(difference_type n) { ptr -= n; return *this; }
    friend Address operator+(Address p, difference_type n) { return p += n; }
    friend Address operator+(difference_type n, Address p) { return p += n; }
    friend Address operator-(Address p, difference_type n) { return p -= n; }
    friend difference_type operator-(Address p, Address q) { return p.ptr-q.ptr; }
    static Address pointer_to(T& obj) { return Address(std::addressof(obj)); }
    friend auto operator<=>(Address, Address) = default;
};

template<class T>
struct Alloc {
    using value_type = T;
    using pointer = Address<T>;
    pointer allocate(size_t n) { return pointer(std::allocator<T>{}.allocate(n)); }
    void deallocate(pointer p, size_t n) { std::allocator<T>{}.deallocate(p.ptr,n); }
    friend bool operator==(Alloc,Alloc) = default;
};

template<class A>
struct Buffer : std::basic_stringbuf<char,std::char_traits<char>,A> {
    using std::basic_stringbuf<char,std::char_traits<char>,A>::overflow;
};

void instantiate() {
    storage<unsigned char>();
    storage<short>();
    storage<int>();
    storage<KwonElement>();
    storage<long long>();
    storage<Bytes<3>>();
    storage<Bytes<16>>();
    policies<std::hash<int>,std::equal_to<int>>();
    policies<Hash,Same>();
    std::list<int> values;
    auto view = values | std::views::chunk_by(std::less<int>{});
    (void)view.begin();
    std::vector<int> array;
    auto indexed = array | std::views::chunk_by(std::less<int>{});
    (void)indexed.begin();
    Buffer<std::allocator<char>> raw;
    Buffer<Alloc<char>> wrapped;
    (void)raw.overflow('a');
    (void)wrapped.overflow('b');
    wrapped.str(std::string{});
    raw.str(std::string{});
}
}
