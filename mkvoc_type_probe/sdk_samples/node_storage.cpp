// Follow allocator rebinding, single-node splice and bucket-local iterators.
#ifndef KWON_SDK_PREAMBLE
#include <algorithm>
#include <flat_map>
#include <forward_list>
#include <list>
#include <map>
#include <memory>
#include <memory_resource>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <variant>
#include <vector>
using KwonElement = int;
#endif

namespace kwon_sdk {
void instantiate(const std::vector<KwonElement>& source, KwonElement* out) {
    // The reversed range can use either pointer verification or a hidden
    // friend of the vector iterator. Both are selected by ADL.
    std::copy(source.rbegin(), source.rend(), out);
    std::copy(std::make_reverse_iterator(source.data() + source.size()),
              std::make_reverse_iterator(source.data()), out);
}

template<class Map>
void inspect_bucket(Map& m, const Map& other) {
    auto b = m.bucket(0);
    if (m.begin(b) != m.end(b)) ++m.begin(b);
    if (other.begin(b) != other.end(b)) ++other.begin(b);
    (void) m.bucket_size(b);
    (void) other.cbegin(b);
    (void) other.cend(b);
}

void instantiate(std::list<KwonElement>& a, std::list<KwonElement>& b) {
    if (!b.empty()) a.splice(a.end(), b, b.begin());
    a.sort();
    a.merge(b);
    a.reverse();
    a.unique();
    std::unordered_multimap<KwonElement, std::string> x;
    std::unordered_map<KwonElement, std::string> y;
    x.emplace(2, "first");
    y.emplace(1, "second");
    inspect_bucket(x, x);
    inspect_bucket(y, y);
    x.merge(y);
    y.merge(x);
    auto node = y.extract(1);
    x.insert(std::move(node));
    auto back = x.extract(2);
    (void) y.insert(std::move(back));
    std::map<KwonElement,std::string> z, dest;
    dest.insert(z.extract(1));
    (void) std::erase_if(y, [](const auto& e) { return e.first == 0; });
}

void instantiate(std::pmr::memory_resource* resource) {
    using T = KwonElement;
    std::pmr::polymorphic_allocator<T> alloc(resource);
    auto a = std::allocate_shared<T>(alloc, 1);
    auto b = std::allocate_shared<T[]>(alloc, 7);
    auto c = std::allocate_shared<T[3]>(alloc, T{});
    auto d = std::allocate_shared_for_overwrite<T>(alloc);
    auto e = std::allocate_shared_for_overwrite<T[4]>(alloc);
    auto f = std::allocate_shared_for_overwrite<T[]>(alloc, 5);
    std::pmr::unordered_multiset<T> unique(resource), more(resource);
    unique.reserve(12);
    unique.merge(more);
    inspect_bucket(unique, more);
    std::flat_map<T, T> ordered;
    std::vector<std::pair<T,T>> input{{2, 3}, {5, 6}};
    ordered.insert(std::sorted_unique, input.begin(), input.end());
    auto it = ordered.begin();
    it += 1;
    it -= 1;
    auto keys = std::move(ordered).extract();
    ordered.replace(std::move(keys.keys), std::move(keys.values));
}

void instantiate(std::pair<std::string, KwonElement>& pair) {
    auto copy = pair;
    pair = copy;
    pair = std::move(copy);
    using V = std::variant<KwonElement, std::string, std::vector<KwonElement>>;
    V left{KwonElement{}}, right{std::string{}};
    left.swap(right);
    V result(std::move(left));
    right = std::move(result);
    (void) std::get<1>(std::move(right));
    (void) std::get<std::string>(std::move(std::as_const(right)));
    std::visit<void>([](const auto&, const auto&) {}, left, right);
}
} // namespace kwon_sdk
