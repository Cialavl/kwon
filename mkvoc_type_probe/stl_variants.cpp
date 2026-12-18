#include <atomic>
#include <list>
#include <ranges>
#include <unordered_map>
#include <unordered_set>

// Exercise storage widths, stateful hash/equality objects, and the
// non-random-access range cache separately from the production probes.
struct Triple { unsigned char bytes[3]; };
struct Wide { unsigned long long lo, hi; };
template struct std::atomic<unsigned char>;
template struct std::atomic<short>;
template struct std::atomic<Triple>;
template struct std::atomic<Wide>;

struct WithHash {
    size_t salt{};
    size_t operator()(int n) const { return std::hash<int>{}(n) ^ salt; }
};
struct Equal {
    unsigned bias{};
    bool operator()(int a, int b) const { return a+bias == b+bias; }
};
template class std::unordered_map<int,int,WithHash,Equal>;
template class std::unordered_multimap<int,int,WithHash,Equal>;
template class std::unordered_set<int,WithHash,Equal>;
template class std::unordered_multiset<int,WithHash,Equal>;
void chunk(std::list<int>& values) {
    auto pieces = values | std::views::chunk_by(std::less<int>{});
    (void)pieces.begin();
}
