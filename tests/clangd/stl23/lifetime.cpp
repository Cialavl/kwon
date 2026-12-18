#include <memory>

int main() {
    alignas(int) unsigned char storage[2 * sizeof(int)]{};
    auto* x = std::start_lifetime_as<int>(storage);
    *x = 11;
    auto* a = std::start_lifetime_as_array<int>(storage, 2);
    a[1] = 5;
    return a[0] == 11 && a[1] == 5 ? 0 : 1;
}
