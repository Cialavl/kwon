// Compile-only instantiations for timed waits, atomic operations and policy dispatch.
#ifndef KWON_SDK_PREAMBLE
#include <algorithm>
#include <atomic>
#include <barrier>
#include <chrono>
#include <condition_variable>
#include <execution>
#include <functional>
#include <memory>
#include <numeric>
#include <shared_mutex>
#include <stop_token>
#include <utility>
using KwonElement = int;
#endif

namespace kwon_sdk {
void instantiate(std::shared_timed_mutex& m, std::stop_token token, std::condition_variable_any& cv) {
    using namespace std::chrono;
    using Lock = std::shared_lock<std::shared_timed_mutex>;
    auto timeout = milliseconds{100};
    auto until = steady_clock::now() + timeout;
    { Lock l(m); }
    { Lock l(m, std::try_to_lock); }
    { Lock l(m, timeout); }
    { Lock l(m, until); }
    Lock l(m, std::defer_lock);
    if (l.try_lock()) l.unlock();
    if (l.try_lock_for(timeout)) l.unlock();
    if (l.try_lock_until(until)) l.unlock();
    l.lock();
    cv.wait_until(l, until);
    cv.wait_for(l, token, timeout, [] { return true; });
    cv.wait_until(l, token, until, [] { return true; });
}

template<class T>
void bit_operations() {
    std::atomic<T> a{};
    volatile std::atomic<T> b{};
    const T mask = 3;
    std::atomic_fetch_and(&a, mask);
    std::atomic_fetch_or(&a, mask);
    std::atomic_fetch_xor(&a, mask);
    std::atomic_fetch_and_explicit(&a, mask, std::memory_order_relaxed);
    std::atomic_fetch_or_explicit(&a, mask, std::memory_order_relaxed);
    std::atomic_fetch_xor_explicit(&a, mask, std::memory_order_relaxed);
    std::atomic_fetch_and(&b, mask);
    std::atomic_fetch_or(&b, mask);
    std::atomic_fetch_xor(&b, mask);
    std::atomic_fetch_and_explicit(&b, mask, std::memory_order_relaxed);
    std::atomic_fetch_or_explicit(&b, mask, std::memory_order_relaxed);
    std::atomic_fetch_xor_explicit(&b, mask, std::memory_order_relaxed);
}

void instantiate() {
    std::barrier sync(1);
    auto ticket = sync.arrive();
    sync.wait(std::move(ticket));
    sync.arrive_and_wait();
    sync.arrive_and_drop();
    bit_operations<unsigned char>();
    bit_operations<unsigned short>();
    bit_operations<unsigned>();
    bit_operations<unsigned long long>();
}

template<class Policy>
void dispatch(Policy policy, KwonElement* first, KwonElement* last, KwonElement* dest) {
    auto n = last - first;
    auto fn = [](auto x) { return x + 1; };
    std::for_each(policy, first, last, fn);
    std::for_each_n(policy, first, n, fn);
    (void) std::find_end(policy, first, last, dest, dest + n);
    (void) std::mismatch(policy, first, last, dest);
    (void) std::equal(policy, first, last, dest, dest + n);
    std::inclusive_scan(policy, first, last, dest, std::plus<>{}, KwonElement{});
    std::transform_inclusive_scan(policy, first, last, dest, std::plus<>{}, fn, KwonElement{});
    std::uninitialized_value_construct(policy, dest, dest + n);
    std::uninitialized_value_construct_n(policy, dest, n);
}
void instantiate(KwonElement* first, KwonElement* last, KwonElement* dest) {
    dispatch(std::execution::seq, first, last, dest);
    dispatch(std::execution::par, first, last, dest);
    dispatch(std::execution::unseq, first, last, dest);
}
} // namespace kwon_sdk
