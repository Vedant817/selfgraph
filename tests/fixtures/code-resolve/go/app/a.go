package app

func Helper() int { return 1 }

type Widget struct{}

func (w Widget) Run() int { return Helper() }

func Make() Widget { return Widget{} }
