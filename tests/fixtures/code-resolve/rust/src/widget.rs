pub trait Draw {
    fn draw(&self) -> i32;
}

pub struct Widget {}

impl Widget {
    pub fn new() -> Self {
        Widget {}
    }

    pub fn run(&self) -> i32 {
        self.render()
    }

    pub fn render(&self) -> i32 {
        2
    }
}

impl Draw for Widget {
    fn draw(&self) -> i32 {
        Self::helper()
    }
}

impl Widget {
    fn helper() -> i32 {
        3
    }
}

pub fn helper() -> i32 {
    1
}
