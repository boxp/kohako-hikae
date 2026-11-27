;; context_prompt.bb CONTEXT_JSON MODE QUESTION : build the prompt for a real-model check from a captured request (system + messages + tools).
;; MODE answer  : "answer the user's question from this context only"
;; MODE action  : "what is your first action for this user message: a tool call (name + arguments) or an answer" (one JSON line)
(require '[cheshire.core :as json] '[clojure.string :as str])
(let [[f mode q] *command-line-args*
      body (json/parse-string (slurp f) true)
      text-of (fn [c] (cond (string? c) c (sequential? c) (str/join "\n" (keep :text c)) (nil? c) "" :else (json/generate-string c)))
      msgs (:messages body)
      render (fn [m] (str "[" (:role m) (when (:name m) (str " " (:name m))) "]\n" (text-of (:content m))
                          (when (seq (:tool_calls m)) (str "\n(tool_calls: " (json/generate-string (mapv :function (:tool_calls m))) ")"))))
      tools (str/join "\n" (map (fn [t] (let [fn (:function t)] (str "- " (:name fn) ": " (:description fn) "\n  parameters: " (json/generate-string (:parameters fn))))) (:tools body)))]
  (println (case mode
             "answer" "以下は、あるアシスタントとの会話の「いまモデルに渡されている文脈」の全部です。この文脈だけを根拠に、最後の [質問] に日本語で答えてください。文脈に無いことは「文脈にない」と書いてください。道具は使わないでください。"
             "action" "以下は、あるアシスタント（あなた）に渡されている文脈の全部と、使える道具の一覧です。最後の [本人の新しい発言] に対して、あなたが最初に取る行動を 1 つだけ答えてください。\n出力は JSON 1 行だけ: 道具を呼ぶなら {\"action\":\"tool\",\"name\":\"<道具の名前>\",\"arguments\":{...}}、道具を使わず答えるなら {\"action\":\"answer\",\"text\":\"<答え>\"}。\n後読みの道具（一覧に名前だけ出ている道具）を使いたい時は、name にその道具の名前、arguments にその道具へ渡したい引数を書いてください（説明の取得は済んだものとします）。実際には道具を実行しないでください。"))
  (println "\n===== 文脈 =====")
  (println (str/join "\n\n" (map render msgs)))
  (println "\n[assistant]\n了解しました。確認して対応します。")
  (when (= mode "action") (println "\n===== 使える道具 =====") (println tools))
  (println (str "\n===== " (if (= mode "action") "[本人の新しい発言]" "[質問]") " ====="))
  (println q))
