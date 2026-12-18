struct Outer {
    struct Options { bool enabled = false; };
    Outer(Options options = {});
    void use(const Options &options = {});
};
