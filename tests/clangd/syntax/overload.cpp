#include <initializer_list>
#include <string_view>

template<class T> struct Values {
    Values(const T &);
    Values(const std::initializer_list<T> &);
};
struct Counts : Values<long long> { using Values::Values; };
struct Name : std::string_view { using std::string_view::string_view; };

int choose(Counts);
void choose(Name);
int one = choose({0});
int two = choose(0);

void reverse(Name);
int reverse(Counts);
int three = reverse({0});
int four = reverse(0);
