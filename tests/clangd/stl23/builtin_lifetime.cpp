#include <memory>
#include <type_traits>
#include <cstdio>

template<class T> T* start_raw(void* ptr) { return __builtin_start_lifetime_as<T>(ptr); }
template<class T> const T* start_raw(const void* ptr) { return __builtin_start_lifetime_as<T>(ptr); }
template<class T> volatile T* start_raw(volatile void* ptr) { return __builtin_start_lifetime_as<T>(ptr); }
template<class T> const volatile T* start_raw(const volatile void* ptr) {
    return __builtin_start_lifetime_as<T>(ptr);
}
template<class T> T* start_array(void* p, int& count) {
    return __builtin_start_lifetime_as_array<T>(p, ++count);
}
struct Value { int n; };
int main() {
    alignas(Value) unsigned char storage[2 * sizeof(Value)]{};
    auto* p = start_raw<Value>(static_cast<void*>(storage));
    p->n = 42;
    auto* q = start_raw<Value>(static_cast<const void*>(storage));
    auto* r = start_raw<Value>(static_cast<volatile void*>(storage));
    auto* s = start_raw<Value>(static_cast<const volatile void*>(storage));
    int count = 1;
    auto* v = start_array<Value>(storage, count);
    if (count != 1 || v[0].n != 42 || q != p || r != p || s != p) return 1;
    std::puts("lifetime cv and count passed");
}
