use std::collections::HashMap;

pub mod store {
    pub struct Store {
        pub items: Vec<String>,
    }

    impl Store {
        pub fn new() -> Self {
            Store { items: Vec::new() }
        }

        pub fn len(&self) -> usize {
            self.items.len()
        }
    }
}

pub trait Named {
    fn name(&self) -> String;
}

pub fn count() -> usize {
    let map: HashMap<String, usize> = HashMap::new();
    store::Store::new().len() + map.len()
}
