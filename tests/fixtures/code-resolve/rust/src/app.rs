use crate::widget::{self, Widget};

pub fn main() -> i32 {
    let w = Widget::new();
    let v = Widget {};
    w.run() + v.render() + widget::helper() + crate::widget::helper()
}
