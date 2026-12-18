// Independent consumers for closed and single-pass ranges, checked with container annotations.
#include <array>
#include <functional>
#include <iterator>
#include <memory_resource>
#include <sstream>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

template class std::basic_string<char16_t>;
template class std::vector<unsigned short>;
template class std::vector<bool>;

std::string read_stream(std::istream& input) {
    using It = std::istreambuf_iterator<char>;
    std::string value{It{input}, It{}};
    value.append(It{input}, It{});
    value.replace(value.begin(), value.end(), It{input}, It{});
    return value;
}

template<class Table, class Range>
void make_tables(Range& entries) {
    auto first = entries.begin();
    auto last = entries.end();
    typename Table::allocator_type alloc;
    typename Table::hasher hash;
    typename Table::key_equal pred;
    Table a(first, last), b(first, last, 32), c(first, last, 32, hash);
    Table d(first, last, 32, hash, pred, alloc), e(first, last, alloc);
    Table f(first, last, 32, alloc), g(first, last, 32, hash, alloc);
    Table h(std::from_range, entries), i(std::from_range, entries, 32);
    Table j(std::from_range, entries, 32, hash), k(std::from_range, entries, 32, hash, pred, alloc);
    Table l(std::from_range, entries, alloc), m(std::from_range, entries, 32, alloc);
    Table n(std::from_range, entries, 32, hash, alloc);
    auto local = h.begin(h.bucket(1));
    auto stop = h.end(h.bucket(1));
    if (local != stop) ++local;
    b.merge(a);
    c.merge(b);
    c.swap(a);
}

void tables() {
    std::array<std::pair<long, int>, 2> pairs{{{1, 2}, {2, 4}}};
    std::array<long, 2> keys{1, 2};
    make_tables<std::unordered_map<long, int>>(pairs);
    make_tables<std::unordered_multimap<long, int>>(pairs);
    make_tables<std::unordered_set<long>>(keys);
    make_tables<std::unordered_multiset<long>>(keys);
    std::vector<bool> flags{true, false};
    std::vector<bool> other(3);
    (void) (flags <=> other);
    (void) (flags == other);
    (void) std::hash<std::vector<bool>>{}(flags);
}
