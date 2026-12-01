package util

type Store struct{}

func NewStore() *Store { return &Store{} }

func (s *Store) Save() int { return 1 }
