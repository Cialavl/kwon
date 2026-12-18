// Member and iterator expressions in nested storage, locale and execution policies.
#ifndef KWON_SDK_PREAMBLE
#include <algorithm>
#include <atomic>
#include <chrono>
#include <codecvt>
#include <deque>
#include <execution>
#include <iterator>
#include <list>
#include <locale>
#include <map>
#include <mdspan>
#include <memory>
#include <memory_resource>
#include <numeric>
#include <ranges>
#include <ratio>
#include <scoped_allocator>
#include <sstream>
#include <string>
#include <utility>
#include <vector>
using KwonElement = int;
using KwonChar = char;
#endif

namespace kwon_sdk {
template<class T>
void storage() {
    using A = std::pmr::polymorphic_allocator<T>;
    A a;
    auto p = std::allocator_traits<A>::allocate(a,1);
    std::allocator_traits<A>::construct(a,p,T{});
    std::allocator_traits<A>::destroy(a,p);
    std::allocator_traits<A>::deallocate(a,p,1);
    (void)std::allocator_traits<A>::select_on_container_copy_construction(a);
    (void)std::allocate_shared<T[]>(a,8);
    (void)std::allocate_shared<T[3]>(a);
    (void)std::allocate_shared_for_overwrite<T[]>(a,5);
    using S = std::scoped_allocator_adaptor<std::allocator<T>,std::allocator<int>>;
    S s;
    auto ptr = s.allocate(2);
    s.construct(ptr,T{});
    s.destroy(ptr);
    s.deallocate(ptr,2);
    (void)s.select_on_container_copy_construction();
    std::vector<T,S> one(3), two(5);
    one.swap(two);
    one = two;
    two = std::move(one);
    std::list<T> list;
    std::copy(two.begin(),two.end(),std::front_inserter(list));
    std::copy(two.begin(),two.end(),std::inserter(list,list.end()));
    std::map<int,T> m;
    std::erase_if(m,[](auto& x){return x.first!=0;});
    std::atomic<T> x{};
    std::atomic_fetch_or(&x,T{1});
    std::atomic_fetch_and(&x,T{2});
    std::atomic_fetch_xor_explicit(&x,T{3},std::memory_order_relaxed);
    volatile std::atomic<T> y{};
    std::atomic_fetch_or(&y,T{1});
    std::atomic_fetch_and(&y,T{2});
    std::atomic_fetch_xor(&y,T{3});
}

template<class T>
void matrices() {
    using E = std::dextents<int,2>;
    using F = std::extents<size_t,2,std::dynamic_extent>;
    E e(2,3);
    F f(e);
    (void)(e==f);
    std::layout_left::mapping<E> left(e);
    std::layout_right::mapping<F> right(f);
    std::layout_stride::mapping<E> a(left);
    std::layout_stride::mapping<F> b(right);
    (void)(a==b);
    (void)(a==left);
    (void)(b==right);
    T arr[6]{};
    std::mdspan<T,E> data(arr,e);
    std::mdspan<const T,F> view(data);
    (void)view.extent(1);
    (void)view.is_exhaustive();
    (void)view.is_unique();
    (void)view.is_strided();
}

template<class Policy>
void algorithms(Policy policy) {
    std::vector<int> a(70), b(70), c(140);
    (void)std::find_if(policy,a.begin(),a.end(),[](int x){return x==1;});
    std::transform(policy,a.begin(),a.end(),b.begin(),[](int x){return x+1;});
    (void)std::reduce(policy,a.begin(),a.end());
    (void)std::partition_copy(policy,a.begin(),a.end(),b.begin(),c.begin(),[](int x){return x<0;});
    (void)std::mismatch(policy,a.begin(),a.end(),b.begin(),b.end());
    (void)std::set_union(policy,a.begin(),a.end(),b.begin(),b.end(),c.begin());
    std::sort(policy,a.begin(),a.end());
}

template<class C>
void facets() {
    std::locale loc;
    C c{};
    (void)std::isalnum(c,loc);
    (void)std::isalpha(c,loc);
    (void)std::isblank(c,loc);
    (void)std::iscntrl(c,loc);
    (void)std::isdigit(c,loc);
    (void)std::isgraph(c,loc);
    (void)std::islower(c,loc);
    (void)std::isprint(c,loc);
    (void)std::ispunct(c,loc);
    (void)std::isspace(c,loc);
    (void)std::isupper(c,loc);
    (void)std::isxdigit(c,loc);
    (void)std::tolower(c,loc);
    (void)std::toupper(c,loc);
}

void instantiate() {
    using T = KwonElement;
    storage<T>();
    matrices<T>();
    algorithms(std::execution::par);
    algorithms(std::execution::unseq);
    facets<KwonChar>();
    using Codec = std::codecvt_utf8<wchar_t>;
    std::wstring_convert<Codec> cv;
    (void)cv.from_bytes("example");
    (void)cv.to_bytes(L"text");
    std::stringbuf buffer;
    std::wbuffer_convert<Codec> converted(&buffer);
    (void)converted.sputc(L'a');
    (void)converted.sgetc();
    using A = std::ratio<2,17>;
    using B = std::ratio<3,19>;
    using Sum = std::ratio_add<A,B>;
    using Product = std::ratio_multiply<A,B>;
    static_assert(std::ratio_less_v<Product,Sum> && !std::ratio_equal_v<A,B>);
    using D = std::chrono::duration<long,A>;
    std::ostringstream os;
    os << D(12);
    (void)std::chrono::duration_cast<std::chrono::milliseconds>(D(42));
}
}
