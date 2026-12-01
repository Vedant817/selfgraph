package app

import "example.com/fixture/go/util"

type Server struct {
	store *util.Store
}

func Main() int {
	w := Widget{}
	return w.Run() + Helper()
}

func Use() int {
	w := Make()
	return w.Run()
}

func (srv *Server) Start() int {
	srv.store.Save()
	return srv.listen()
}

func (srv *Server) listen() int {
	s := util.NewStore()
	return s.Save()
}
