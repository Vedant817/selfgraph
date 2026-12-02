package main

import "net/http"

type server struct{}

func (s *server) getItem(w http.ResponseWriter, r *http.Request) {}

func health(w http.ResponseWriter, r *http.Request) {}

func main() {
	var s server
	mux := http.NewServeMux()
	http.HandleFunc("/health", health)
	mux.HandleFunc("GET /items/{id}", s.getItem)
	router.HandleFunc("/orders/{id}", health).Methods("POST", "PUT")
	mux.HandleFunc("example.com/x", health)
}
