#include <string>

namespace shapes {

class Circle {
public:
    double area() const {
        return scale(3.14);
    }

    double scale(double value) const;
};

}

double shapes::Circle::scale(double value) const {
    return value * 2;
}
