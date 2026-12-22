package main

func main() {
	Serve(func(message string, run *Run) (string, error) {
		return "You said: " + message, nil
	})
}
