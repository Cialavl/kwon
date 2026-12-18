// Independent audit TU. This file is never fed into the editor index.
#include <atomic>
#include <complex>
#include <deque>
#include <fstream>
#include <forward_list>
#include <list>
#include <map>
#include <optional>
#include <queue>
#include <set>
#include <sstream>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

template class std::vector<long>;
template class std::vector<std::wstring>;
template class std::vector<bool>;
template class std::deque<int>;
template class std::list<short>;
template class std::forward_list<int>;
template class std::basic_string<char>;
template class std::basic_string<wchar_t>;
template class std::basic_string_view<char>;
template class std::map<int, int>;
template class std::multimap<short, int>;
template class std::set<long>;
template class std::multiset<int>;
template class std::unordered_map<short, int>;
template class std::unordered_multimap<int, int>;
template class std::unordered_set<short>;
template class std::unordered_multiset<long>;
template class std::optional<int>;
template class std::optional<std::string>;
template struct std::atomic<int>;
template struct std::atomic<long long>;
template class std::basic_filebuf<char>;
template class std::basic_stringbuf<wchar_t>;
template class std::basic_istream<char>;
template class std::basic_ostream<wchar_t>;
template class std::basic_ifstream<char>;
template class std::basic_ofstream<wchar_t>;
template class std::basic_stringstream<char>;
