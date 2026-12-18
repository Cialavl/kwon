// Instantiate converting operations, ref-qualified monadic calls and state transitions.
#ifndef KWON_SDK_PREAMBLE
#include <atomic>
#include <complex>
#include <functional>
#include <future>
#include <memory>
#include <optional>
#include <string>
#include <tuple>
#include <utility>
#include <vector>
using KwonElement = int;
using KwonChar = char;
#endif

namespace kwon_sdk {
template<class R, class S>
void scalar(std::complex<R>& z, std::complex<S> w, R x) {
    z = x;
    z += x;
    z -= x;
    z *= x;
    z /= x;
    z = w;
    z += w;
    z -= w;
    z *= w;
    z /= w;
}

template<class T>
void inspect(std::optional<T>& value) {
    auto to_int = [](const T&) { return 1; };
    auto keep = [](const T& item) { return std::optional<T>{item}; };
    (void) value.transform(to_int);
    (void) value.and_then(keep);
    (void) std::as_const(value).transform(to_int);
    (void) std::as_const(value).and_then(keep);
    (void) std::move(std::as_const(value)).transform(to_int);
    (void) std::move(std::as_const(value)).and_then(keep);
    (void) std::move(value).and_then(keep);
    (void) std::move(value).transform(to_int);
    (void) std::move(value).or_else([] { return std::optional<T>{}; });
}

template<class T>
void atom(T n) {
    volatile std::atomic<T> v(n);
    (void) v.fetch_add(n);
    (void) v.fetch_sub(n);
    (void) v.fetch_xor(n);
    (void) v.fetch_or(n);
    (void) v.fetch_and(n);
    alignas(std::atomic_ref<T>::required_alignment) T data{};
    const std::atomic_ref<T> ref(data);
    T expected = ref.load();
    (void) ref.compare_exchange_strong(expected, n);
    (void) ref.compare_exchange_weak(expected, n);
    (void) ref.exchange(n);
    ref.store(n);
    ref.notify_one();
    ref.notify_all();
}

void instantiate() {
    std::complex<float> a;
    std::complex<double> b;
    std::complex<long double> c;
    scalar(a, b, 1.0f);
    scalar(b, c, 1.0);
    scalar(c, a, 1.0L);
    atom<short>(1);
    atom<int>(1);
    atom<signed char>(1);
    atom<long long>(1);
    std::optional<KwonElement> x;
    std::optional<std::basic_string<KwonChar>> str;
    inspect(x);
    inspect(str);
    std::optional<std::vector<int>> v;
    v.emplace({2, 3, 4});
    inspect(v);
    std::optional<short> small{7};
    x = small;
    x = std::move(small);
    std::move_only_function<int() noexcept> first([]() noexcept { return 2; });
    std::move_only_function<int()> second(std::move(first));
    std::move_only_function<int()> third;
    swap(second, third);
    third = nullptr;
    (void) (nullptr == third);
    std::promise<KwonElement&> result;
    KwonElement element{};
    auto future = result.get_future().share();
    result.set_value_at_thread_exit(element);
    (void) future.valid();
    std::packaged_task<int()> task([] { return 1; });
    task.make_ready_at_thread_exit();
    task.reset();
}
}
