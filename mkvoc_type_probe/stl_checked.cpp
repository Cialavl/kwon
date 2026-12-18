// Independently compiled with iterator debugging. Never read by the editor index.
#include <atomic>
#include <complex>
#include <deque>
#include <flat_map>
#include <flat_set>
#include <forward_list>
#include <list>
#include <map>
#include <mdspan>
#include <memory_resource>
#include <optional>
#include <ranges>
#include <spanstream>
#include <sstream>
#include <string>
#include <syncstream>
#include <tuple>
#include <unordered_map>
#include <unordered_set>
#include <variant>
#include <vector>

template class std::basic_string<char32_t>;
template class std::basic_string_view<char32_t>;
template class std::basic_string_view<wchar_t>;
template class std::basic_string_view<char16_t>;
template class std::vector<double>;
template class std::vector<bool>;
template class std::deque<wchar_t>;
template class std::list<unsigned>;
template class std::forward_list<unsigned>;
template class std::map<unsigned,long>;
template class std::multimap<unsigned,long>;
template class std::unordered_map<unsigned,long>;
template class std::unordered_set<unsigned>;
template class std::unordered_multimap<unsigned,long>;
template class std::unordered_multiset<unsigned>;
template class std::flat_set<short>;
template class std::flat_map<unsigned,unsigned>;
template class std::optional<unsigned long>;
template class std::optional<std::wstring>;
template class std::basic_spanbuf<wchar_t>;
template class std::basic_spanstream<char>;
template class std::basic_ispanstream<wchar_t>;
template class std::basic_ospanstream<char>;
template class std::basic_syncbuf<char>;
template class std::basic_osyncstream<wchar_t>;
template class std::complex<float>;
template class std::complex<double>;
template class std::complex<long double>;
template class std::basic_string<char,std::char_traits<char>,std::pmr::polymorphic_allocator<char>>;
template class std::vector<long,std::pmr::polymorphic_allocator<long>>;
template class std::list<unsigned,std::pmr::polymorphic_allocator<unsigned>>;
template class std::mdspan<const unsigned,std::dextents<long,3>>;
template class std::layout_right::mapping<std::extents<int,3,4>>;
template class std::layout_left::mapping<std::dextents<long,3>>;
template class std::layout_stride::mapping<std::dextents<unsigned,3>>;

template<class T>
void fetch(T& object) {
    std::atomic_ref<T> ref(object);
    volatile std::atomic<T> x(object);
    (void)ref.load();
    ref.store(object);
    ref.exchange(object);
    ref.fetch_add(1);
    ref.fetch_sub(1);
    ref.fetch_and(1);
    ref.fetch_or(2);
    ref.fetch_xor(1);
    x.fetch_or(1);
    x.fetch_add(1);
    x.fetch_sub(1);
    x.fetch_and(1);
    x.fetch_xor(1);
}

void operations(std::string& text, std::vector<long>& v) {
    std::flat_map<short,short,std::less<short>,std::deque<short>,std::deque<short>> flat;
    flat.insert(std::pair<short,short>{1,2});
    flat.replace(std::deque<short>{1,2},std::deque<short>{3,4});
    std::flat_set<short,std::less<short>,std::deque<short>> sorted;
    sorted.insert(2);
    sorted.replace(std::deque<short>{3,4});
    std::deque<int> other{1,3,5,7};
    (void)std::ranges::find(other,7);
    std::unordered_set<std::string> unique;
    unique.emplace("sample");
    short a1{};
    long a2{};
    long long a3{};
    unsigned char a4{};
    fetch(a1);
    fetch(a2);
    fetch(a3);
    fetch(a4);
    std::tuple<long,long long> refs;
    refs = std::pair{2,3};
    std::unordered_map<long,int> left, right;
    right.emplace(100,3);
    left.reserve(100);
    left.merge(right);
    left.erase(100);
    std::map<unsigned,unsigned> indexed;
    unsigned key = 17;
    indexed.try_emplace(key, 13);
    indexed.insert_or_assign(indexed.end(),key,12u);
    indexed.insert_or_assign(indexed.begin(),42u,9u);
    indexed.try_emplace(indexed.end(),5u,7u);
    text.insert(text.end(),text.cbegin(),text.cend());
    text.append(text.begin(),text.end());
    text.replace(text.cbegin(),text.cend(),text.begin(),text.end());
    v.insert(v.begin(),v.size(),0L);
    v.assign_range(text);
    (void)std::ranges::data(v);
    (void)std::ranges::data(text);
    auto pieces = text | std::views::lazy_split('x');
    for (auto group:pieces) for (auto ch:group) (void)ch;
    std::list<int> seq;
    for (auto window:seq|std::views::slide(2)) (void)window;
    std::vector<int> ints;
    std::pmr::vector<int> memory;
    memory.assign(ints.begin(),ints.end());
    auto a = std::make_shared<std::vector<int>>(ints);
    auto b = std::weak_ptr(a).lock();
    std::variant<int,std::string> value;
    value.emplace<1>(text);
    std::visit([](auto& arg){(void)arg;},value);
}
