struct View { const char *data; };
bool matches(View);
bool test() {
    constexpr View suffix{"ok"};
    return [] { return matches(suffix); }();
}
