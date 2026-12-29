package main

import (
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net/http"
	"os"
	"time"
)

func readDiff(path string) (string, error) {
	if path != "" {
		data, err := os.ReadFile(path)
		if err != nil {
			return "", err
		}
		return string(data), nil
	}
	data, err := io.ReadAll(os.Stdin)
	if err != nil {
		return "", err
	}
	return string(data), nil
}

type reviewRequest struct {
	Diff string `json:"diff"`
}

type reviewResponse struct {
	Summary string   `json:"summary"`
	Notes   []string `json:"notes"`
}

func review(client *http.Client, baseURL, apiKey, diff string) (reviewResponse, error) {
	body, err := json.Marshal(reviewRequest{Diff: diff})
	if err != nil {
		return reviewResponse{}, err
	}

	req, err := http.NewRequest(http.MethodPost, baseURL+"/review", bytes.NewReader(body))
	if err != nil {
		return reviewResponse{}, err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-API-Key", apiKey)

	resp, err := client.Do(req)
	if err != nil {
		return reviewResponse{}, err
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		msg, _ := io.ReadAll(resp.Body)
		return reviewResponse{}, fmt.Errorf("server returned %d: %s", resp.StatusCode, msg)
	}

	var result reviewResponse
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return reviewResponse{}, err
	}
	return result, nil
}

func main() {
	url := flag.String("url", "http://localhost:8080", "base URL of the review service")
	file := flag.String("file", "", "path to a diff file (default: read from stdin)")
	flag.Parse()

	diff, err := readDiff(*file)
	if err != nil {
		fmt.Fprintln(os.Stderr, "error:", err)
		os.Exit(1)
	}
	apiKey := os.Getenv("REVIEW_API_KEY")
	if apiKey == "" {
		fmt.Fprintln(os.Stderr, "error: REVIEW_API_KEY is not set")
		os.Exit(1)
	}

	client := &http.Client{Timeout: 60 * time.Second}
	result, err := review(client, *url, apiKey, diff)
	if err != nil {
		fmt.Fprintln(os.Stderr, "error:", err)
		os.Exit(1)
	}

	fmt.Println("Summary:", result.Summary)
	fmt.Println("Notes:")
	for i, note := range result.Notes {
		fmt.Printf("  %d. %s\n", i+1, note)
	}
}
