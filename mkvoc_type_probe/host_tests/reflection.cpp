// Isolated editor input. No engine headers or project build required.
UENUM(BlueprintType)
enum class ELightMode { Off, Pulse };
UCLASS()
class BEACON_API ALightBeacon : public AActor {
    GENERATED_BODY()
public:
    UPROPERTY(EditAnywhere, meta=(DisplayName="灯光模式"))
    ELightMode Mode = ELightMode::Off;
    UFUNCTION(BlueprintCallable)
    void SetMode(ELightMode NewMode);
    static constexpr int MaxCount = 2;
    /* 😀 */ int Value;
    // int Skip;
};

#define DECLARE_PAIR(T, N) std::pair<T, T> N
namespace demo {
template<class T> struct Box {
    Box();
    ~Box() {}
    T value;
    void set(T x);
};
template<class T> void Box<T>::set(T x) { value = x; }
}
