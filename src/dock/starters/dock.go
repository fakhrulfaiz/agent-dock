// Talks with agent-dock, so that main.go only has to answer. Needs Go 1.22 or newer, and no packages.
//
//	func main() {
//		Serve(func(message string, run *Run) (string, error) {
//			return "You said: " + message, nil
//		})
//	}

package main

import (
	"bufio"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"runtime/debug"
	"strconv"
	"strings"
	"sync"
)

const protocol = 1

// Said is one message of the conversation so far. Role is "user" or "assistant".
type Said struct {
	Role    string `json:"role"`
	Content string `json:"content"`
}

// Tool is a tool of an MCP server the agent may use.
type Tool struct {
	Name        string          `json:"name"`
	Server      string          `json:"server"`
	Tool        string          `json:"tool"`
	Description string          `json:"description"`
	Schema      json.RawMessage `json:"schema"`
}

// Picture is a picture in the answer of a tool. Type is such as image/png, and Data is base64.
type Picture struct {
	Type string `json:"type"`
	Data string `json:"data"`
}

// File is a file that came with the message. Path is where the program can read it.
type File struct {
	Name string `json:"name"`
	Type string `json:"type"`
	Size int64  `json:"size"`
	Path string `json:"path"`
}

type usage struct {
	Input  int `json:"input_tokens"`
	Output int `json:"output_tokens"`
	Cached int `json:"cached_tokens"`
}

type request struct {
	Op       string `json:"op"`
	Protocol int    `json:"protocol"`
	Tools    []Tool `json:"tools"`
	Run      string `json:"run"`
	Context  string `json:"context"`
	Model    string `json:"model"`
	Earlier  []Said `json:"earlier"`
	Messages []struct {
		Text  string `json:"text"`
		Files []File `json:"files"`
	} `json:"messages"`
	Data json.RawMessage `json:"data"`
	Page map[string]any  `json:"page"`
	ID   string          `json:"id"`
	OK   bool            `json:"ok"`
	Text string          `json:"text"`

	Pictures []Picture `json:"pictures"`
	Shows    struct {
		State []string `json:"state"`
		Tools []string `json:"tools"`
	} `json:"shows"`
}

type fields map[string]any

var (
	output  = os.Stdout
	writing sync.Mutex
	tools   []Tool
	shows   = map[string]bool{} // what agent.yaml lets a page see: "state plan", "tool find"
)

func send(message fields) {
	line, err := json.Marshal(message)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		return
	}
	writing.Lock()
	defer writing.Unlock()
	output.Write(append(line, '\n'))
}

// Run is the message your function answers.
type Run struct {
	History      []Said          // what was said before, oldest first
	Data         json.RawMessage // with `takes` in agent.yaml: the message as an object, for json.Unmarshal
	Page         map[string]any  // with `page_state` in agent.yaml: what a web page has set
	Files        []File          // that came with the message
	Model        string          // the model that was chosen, or empty
	Conversation string          // the same for all messages of one conversation
	Tools        []Tool          // of the MCP servers in agent.yaml

	mutex  sync.Mutex
	id     string
	said   strings.Builder
	step   int
	open   bool
	gave   any
	tokens *usage
	cost   float64
	calls  map[string]chan request
	number int
	shown  fields
	used   int
	answer chan string // set while a question waits
}

func (r *Run) send(kind string, more fields) {
	more["type"], more["run"] = kind, r.id
	send(more)
}

func (r *Run) end(state string) {
	if r.open {
		r.send("node", fields{"id": "step-" + strconv.Itoa(r.step), "state": state, "gave": shown(r.gave)})
	}
	r.open, r.gave = false, nil
}

// Gave says what came out of the step. It is kept only with `record: true` in agent.yaml.
func (r *Run) Gave(value any) {
	r.mutex.Lock()
	defer r.mutex.Unlock()
	r.gave = value
}

// shown is anything as text for a person.
func shown(value any) any {
	if value == nil {
		return nil
	}
	text, ok := value.(string)
	if !ok {
		made, err := json.MarshalIndent(value, "", "  ")
		if err != nil {
			return nil
		}
		text = string(made)
	}
	if letters := []rune(text); len(letters) > 20001 {
		text = string(letters[:20001])
	}
	return text
}

// Step shows what the program does now. The step before it is done.
// After the name you can give what goes into it, which is kept only with `record: true` in agent.yaml.
func (r *Run) Step(name string, got ...any) {
	r.mutex.Lock()
	defer r.mutex.Unlock()
	r.end("done")
	r.step++
	r.open = true
	step := fields{"id": "step-" + strconv.Itoa(r.step), "node": name}
	if len(got) > 0 {
		step["got"] = shown(got[0])
	}
	r.send("step", step)
}

// Show shows a value on a web page that talks over AG-UI, when agent.yaml has the name in `state` under `shows`.
func (r *Run) Show(name string, value any) {
	if !shows["state "+name] {
		return
	}
	r.mutex.Lock()
	defer r.mutex.Unlock()
	values := fields{name: value}
	for one, before := range r.shown {
		if one != name {
			values[one] = before
		}
	}
	r.shown = values
	r.send("state", fields{"values": values})
}

// Think sends a piece of what a model thinks before it answers. A web page sees it with `reasoning: true` under `shows`.
func (r *Run) Think(text string) {
	r.mutex.Lock()
	defer r.mutex.Unlock()
	if text != "" {
		r.send("thought", fields{"text": text})
	}
}

// Used says that the program used a tool of its own. A page sees it when agent.yaml has the name in `tools` under `shows`.
func (r *Run) Used(name string, arguments map[string]any, answer any) {
	if !shows["tool "+name] {
		return
	}
	if arguments == nil {
		arguments = map[string]any{}
	}
	result := shown(answer)
	if result == nil {
		result = ""
	}
	r.mutex.Lock()
	defer r.mutex.Unlock()
	r.used++
	r.send("used", fields{"id": "used-" + strconv.Itoa(r.used), "name": name, "arguments": arguments, "result": result})
}

// Say sends the next piece of the reply. What the function returns comes after it.
func (r *Run) Say(text string) {
	r.mutex.Lock()
	defer r.mutex.Unlock()
	if text != "" {
		r.said.WriteString(text)
		r.send("token", fields{"text": text})
	}
}

// Ask asks the person and waits for the answer. The page shows the choices as buttons.
func (r *Run) Ask(question string, choices ...string) string {
	r.mutex.Lock()
	if r.answer != nil {
		r.mutex.Unlock()
		panic("only one question can wait at a time")
	}
	more := fields{"question": question, "usage": r.tokens}
	if len(choices) > 0 {
		named := []fields{}
		for _, name := range choices {
			named = append(named, fields{"name": name})
		}
		more["ask"] = fields{"choices": named}
	}
	answer := make(chan string, 1)
	r.answer, r.open = answer, false
	r.send("interrupt", more)
	r.mutex.Unlock()
	return <-answer
}

// goOn takes the answer to a question. It comes as a new message, and what follows belongs to that one.
func (r *Run) goOn(next request, text string) bool {
	r.mutex.Lock()
	defer r.mutex.Unlock()
	if r.answer == nil {
		return false
	}
	answer := r.answer
	r.id, r.answer, r.tokens, r.cost = next.Run, nil, nil, 0
	r.said.Reset()
	answer <- text
	return true
}

// Use uses a tool of an MCP server and returns its answer as text.
func (r *Run) Use(name string, arguments map[string]any) (string, error) {
	text, _, err := r.Look(name, arguments)
	return text, err
}

// Look is Use, and also returns the pictures in the answer.
func (r *Run) Look(name string, arguments map[string]any) (string, []Picture, error) {
	if arguments == nil {
		arguments = map[string]any{}
	}
	found, err := r.ask("call", fields{"name": name, "arguments": arguments})
	return found.Text, found.Pictures, err
}

// ask sends something that agent-dock answers, and waits for the answer.
func (r *Run) ask(kind string, more fields) (request, error) {
	r.mutex.Lock()
	r.number++
	id := "call-" + strconv.Itoa(r.number)
	result := make(chan request, 1)
	r.calls[id] = result
	more["id"] = id
	r.send(kind, more)
	r.mutex.Unlock()
	found := <-result
	if !found.OK {
		return request{}, errors.New(found.Text)
	}
	return found, nil
}

// File gives the person a file from the agent's folder or the temporary folder. It is copied at once.
// After the path you can give the name that the person sees.
func (r *Run) File(path string, name ...string) error {
	full, err := filepath.Abs(path)
	if err != nil {
		return err
	}
	more := fields{"path": full}
	if len(name) > 0 {
		more["name"] = name[0]
	}
	_, err = r.ask("file", more)
	return err
}

// AskAgent asks another agent that is listed under `agents` in agent.yaml, and returns its reply.
// The message is a string, or a map for an agent that `takes` an object. After it you can name files that it gets too.
func (r *Run) AskAgent(agent string, message any, files ...string) (string, error) {
	arguments, ok := message.(map[string]any)
	if !ok {
		arguments = map[string]any{"message": fmt.Sprint(message)}
	}
	for _, one := range r.Tools {
		if one.Server == "agents" && one.Tool == agent {
			more := fields{"name": one.Name, "arguments": arguments}
			if len(files) > 0 {
				more["files"] = files
			}
			found, err := r.ask("call", more)
			return found.Text, err
		}
	}
	return "", fmt.Errorf("there is no agent %s that this one may ask. Add it to agents in agent.yaml", agent)
}

func (r *Run) result(found request) {
	r.mutex.Lock()
	defer r.mutex.Unlock()
	if waiting := r.calls[found.ID]; waiting != nil {
		delete(r.calls, found.ID)
		waiting <- found
	}
}

// Usage adds the tokens of a call to a model.
func (r *Run) Usage(input, output, cached int) {
	r.mutex.Lock()
	defer r.mutex.Unlock()
	if r.tokens == nil {
		r.tokens = &usage{}
	}
	r.tokens.Input += input
	r.tokens.Output += output
	r.tokens.Cached += cached
}

// Spent adds what a call has cost, in a currency such as "USD".
func (r *Run) Spent(amount float64, currency string) {
	r.mutex.Lock()
	defer r.mutex.Unlock()
	r.cost += amount
	r.send("spent", fields{"cost": fields{"amount": r.cost, "currency": currency}, "context": nil})
}

func (r *Run) work(answer func(string, *Run) (string, error), message string) {
	rest, err := func() (rest string, err error) {
		defer func() {
			if wrong := recover(); wrong != nil {
				fmt.Fprintf(os.Stderr, "panic: %v\n%s", wrong, debug.Stack())
				err = fmt.Errorf("%v", wrong)
			}
		}()
		return answer(message, r)
	}()
	r.mutex.Lock()
	defer r.mutex.Unlock()
	if err != nil {
		r.end("failed")
		r.send("error", fields{"message": err.Error()})
		return
	}
	r.end("done")
	r.send("done", fields{"reply": r.said.String() + rest, "streamed": r.said.String(), "usage": r.tokens})
}

// Serve answers the messages of agent-dock until it closes the connection.
func Serve(answer func(message string, run *Run) (string, error)) {
	os.Stdout = os.Stderr // the standard output is for messages, so what you print goes to the log
	input := bufio.NewReader(os.Stdin)
	var current *Run
	for {
		line, err := input.ReadBytes('\n')
		if err != nil {
			os.Exit(0)
		}
		var next request
		if err := json.Unmarshal(line, &next); err != nil {
			fmt.Fprintln(os.Stderr, err)
			continue
		}
		switch next.Op {
		case "load":
			tools = next.Tools
			for _, name := range next.Shows.State {
				shows["state "+name] = true
			}
			for _, name := range next.Shows.Tools {
				shows["tool "+name] = true
			}
			if next.Protocol != protocol {
				send(fields{"type": "loaded", "ok": false, "protocol": protocol, "problem": "dock.go is of another version than agent-dock. Make a new agent and copy its dock.go"})
				continue
			}
			send(fields{"type": "loaded", "ok": true, "protocol": protocol, "abilities": []string{"stream", "steps", "ask", "models", "usage"}})
		case "run":
			texts, files := []string{}, []File{}
			for _, message := range next.Messages {
				texts = append(texts, message.Text)
				files = append(files, message.Files...)
			}
			text := strings.Join(texts, "\n\n")
			if current == nil || !current.goOn(next, text) {
				current = &Run{History: next.Earlier, Data: next.Data, Page: next.Page, shown: next.Page, Files: files, Model: next.Model, Conversation: next.Context, Tools: tools, id: next.Run, calls: map[string]chan request{}}
				go current.work(answer, text)
			}
		case "result":
			if current != nil {
				current.result(next)
			}
		}
	}
}
