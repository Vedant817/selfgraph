package sample

import (
	"fmt"
	"strings"
)

type Store struct {
	items []string
}

type Reader interface {
	Read() string
}

func (s *Store) Read() string {
	return strings.Join(s.items, ",")
}

func NewStore() *Store {
	fmt.Println("new")
	return &Store{}
}
