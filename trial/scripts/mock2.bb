#!/usr/bin/env bb
;; BOXP-706 TD-03 trial: local OpenAI-compatible stand-in (conversation model + summary model).
;; Usage: bb mock2.bb PORT STATE_DIR
;; A request with a `tools` list is the conversation ("main"); one without is an auxiliary call ("aux").
;; STATE_DIR/mode      : mock | fail | codex  (how aux calls are answered)
;; STATE_DIR/codex_cap : max real `codex exec` aux calls for this arm (default 0)
;; STATE_DIR/ratio     : mock summary size as a fraction of the aux input bytes (default 0.08)
;; usage.prompt_tokens is reported as request bytes / 3 (stand-in for a real tokenizer).
(require '[org.httpkit.server :as srv] '[cheshire.core :as json] '[clojure.string :as str]
         '[clojure.java.io :as io] '[babashka.process :as p])
(def port (parse-long (first *command-line-args*)))
(def sdir (second *command-line-args*))
(def codex-calls (atom 0))
(def fail-streak (atom 0))
(def lock (Object.))
(defn slurp-or [f d] (let [x (io/file sdir f)] (if (.exists x) (str/trim (slurp x)) d)))
(defn nbytes [s] (count (.getBytes (str s) "UTF-8")))
(defn text-of [c]
  (cond (string? c) c
        (sequential? c) (str/join "\n" (keep #(or (:text %) (get % "text")) c))
        (nil? c) "" :else (json/generate-string c)))
(defn log! [m] (locking lock (spit (io/file sdir "requests.jsonl") (str (json/generate-string m) "\n") :append true)))

(defn mock-summary [msgs]
  (let [src (str/join "\n" (map #(text-of (:content %)) (rest msgs)))
        ratio (parse-double (slurp-or "ratio" "0.08"))
        want (-> (* ratio (nbytes src)) long (max 900) (min 36000))
        body (str/replace src #"\s+" " ")
        ;; take the tail of the source (newest material) as filler text of the wanted size
        nchar (quot want 3)
        cut (subs body (max 0 (- (count body) nchar)))]
    (str "模擬要約(" want "B): " cut)))

(defn codex-summary [msgs kind]
  (let [cap (parse-long (slurp-or "codex_cap" "0"))]
    (cond
      (>= @fail-streak 3) {:error "stop: 3 consecutive codex failures"}
      (>= @codex-calls cap) {:error (str "stop: codex call cap " cap " reached")}
      :else
      (let [n (swap! codex-calls inc)
            work (io/file sdir "codex-work") _ (.mkdirs work)
            out (io/file sdir (str "codex-out-" n ".txt"))
            prompt (str "次の [system] と [user] は、会話履歴の要約器への入力です。[system] の指示に従い、要約本文だけを出力してください。道具は使わないでください。\n\n"
                        (str/join "\n\n" (map #(str "[" (:role %) "]\n" (text-of (:content %))) msgs)))
            _ (spit (io/file sdir (str "codex-in-" n ".txt")) prompt)
            t0 (System/currentTimeMillis)
            r (try @(p/process {:dir (str work) :out :string :err :string :in prompt}
                               "timeout" "170" "codex" "exec" "--skip-git-repo-check" "--ephemeral"
                               "-m" "gpt-5.6-luna" "-c" "model_reasoning_effort=low" "-s" "read-only"
                               "-o" (str out) "-")
                   (catch Exception e {:exit -1 :err (str e)}))
            txt (when (.exists out) (str/trim (slurp out)))
            quota (boolean (re-find #"(?i)usage limit|rate limit|\b429\b" (str (:err r))))]
        (when quota (reset! fail-streak 3))
        (spit (io/file sdir "codex-calls.jsonl")
              (str (json/generate-string {:n n :kind kind :exit (:exit r) :ms (- (System/currentTimeMillis) t0)
                                          :prompt_bytes (nbytes prompt) :out_bytes (nbytes txt)
                                          :tokens (second (re-find #"(?i)tokens used\s*\n?\s*([\d,]+)" (str (:err r) (:out r))))
                                          :quota quota :label (slurp-or "label" "")}) "\n") :append true)
        (if (and (zero? (:exit r)) (seq txt))
          (do (reset! fail-streak 0) {:text txt})
          (do (swap! fail-streak inc) {:error (str "codex exit " (:exit r))}))))))

(defn last-user [msgs] (text-of (:content (last (filter #(= "user" (:role %)) msgs)))))
(defn after-last-user [msgs]
  (let [i (last (keep-indexed #(when (= "user" (:role %2)) %1) msgs))] (if i (subvec (vec msgs) (inc i)) [])))

(defn main-reply [msgs tool-names]
  (let [u (last-user msgs)
        tail (after-last-user msgs)
        done (count (filter #(= "tool" (:role %)) tail))
        files (some-> (re-find #"FILES:([\w.,\-/]+)" u) second (str/split #","))
        [_ pkind probe] (re-find #"(PROBET?):(\S+)" u)
        [_ rkind rarg] (re-find #"(RECALLREF|RECALL):([^\n]+)" u)
        [_ memo] (re-find #"MEMO:([^\n]+)" u)
        margs (when memo {:target "memory" :operations [{:action "add" :content (str/trim memo)}]})
        rargs (when rkind (if (= rkind "RECALLREF") {:ref (str/trim rarg) :around 1} {:query (str/trim rarg)}))
        sargs (cond-> {:query probe} (= pkind "PROBET") (assoc :role_filter "tool"))
        has? (set tool-names)
        lastm (last msgs)]
    (cond
      (and files (< done (count files)))
      {:tool {:name "read_file" :arguments (json/generate-string {:path (let [root (slurp-or "files_root" "")] (str (when (seq root) (str root "/")) (nth files done)))})}}
      (and memo (zero? done))
      (cond (has? "memory") {:tool {:name "memory" :arguments (json/generate-string margs)}}
            (has? "tool_call") {:tool {:name "tool_call" :arguments (json/generate-string {:calls [{:name "memory" :arguments margs}]})}}
            :else {:text "memory がありません。"})
      (and memo (= "tool" (:role lastm)))
      {:text (str "memory結果: " (let [t (text-of (:content lastm))] (subs t 0 (min 600 (count t)))))}
      (and rkind (zero? done))
      (cond (has? "recall") {:tool {:name "recall" :arguments (json/generate-string rargs)}}
            (has? "tool_call") {:tool {:name "tool_call" :arguments (json/generate-string {:calls [{:name "recall" :arguments rargs}]})}}
            :else {:text "recall がありません。"})
      (and rkind (= "tool" (:role lastm)))
      {:text (str "recall結果: " (let [t (text-of (:content lastm))] (subs t 0 (min 9000 (count t)))))}
      (and probe (zero? done))
      (cond (has? "lcm_grep") {:tool {:name "lcm_grep" :arguments (json/generate-string {:query probe})}}
            (has? "session_search") {:tool {:name "session_search" :arguments (json/generate-string sargs)}}
            (has? "tool_call") {:tool {:name "tool_call" :arguments (json/generate-string {:calls [{:name "session_search" :arguments sargs}]})}}
            :else {:text "検索の道具がありません。"})
      (and probe (= "tool" (:role lastm)))
      {:text (str "検索結果: " (let [t (text-of (:content lastm))] (subs t 0 (min 9000 (count t)))))}
      :else
      {:text (str "了解しました。「" (subs u 0 (min 30 (count u))) "」の件ですね。"
                  (when files (str "ファイル" (count files) "件を確認しました。"))
                  (str/join (repeat (+ 4 (mod (count u) 9)) "状況を確認して順に対応します。必要なら後で詳しく報告します。")))})))

(defn completion [model r stream? ptok]
  (let [id (str "chatcmpl-" (System/nanoTime))
        ctok (quot (nbytes (or (:text r) (json/generate-string (:tool r)))) 3)
        usage {:prompt_tokens ptok :completion_tokens ctok :total_tokens (+ ptok ctok)}
        msg (if (:tool r)
              {:role "assistant" :content nil
               :tool_calls [{:index 0 :id (str "call_" (System/nanoTime)) :type "function" :function (:tool r)}]}
              {:role "assistant" :content (:text r)})
        fin (if (:tool r) "tool_calls" "stop")]
    (if stream?
      {:status 200 :headers {"Content-Type" "text/event-stream"}
       :body (str "data: " (json/generate-string {:id id :object "chat.completion.chunk" :model model
                                                  :choices [{:index 0 :delta msg :finish_reason nil}]}) "\n\n"
                  "data: " (json/generate-string {:id id :object "chat.completion.chunk" :model model
                                                  :choices [{:index 0 :delta {} :finish_reason fin}] :usage usage}) "\n\n"
                  "data: [DONE]\n\n")}
      {:status 200 :headers {"Content-Type" "application/json"}
       :body (json/generate-string {:id id :object "chat.completion" :model model :usage usage
                                    :choices [{:index 0 :message (update msg :tool_calls (fn [t] (when t (mapv #(dissoc % :index) t))))
                                               :finish_reason fin}]})})))

(defn handler [req]
  (cond
    (and (= :get (:request-method req)) (str/ends-with? (:uri req) "/models"))
    {:status 200 :headers {"Content-Type" "application/json"}
     :body (json/generate-string {:object "list" :data [{:id "mock-sol" :object "model" :context_length 272000}]})}
    (and (= :post (:request-method req)) (str/ends-with? (:uri req) "/chat/completions"))
    (let [raw (slurp (:body req))
          body (json/parse-string raw true)
          msgs (:messages body)
          tools (:tools body)
          main? (boolean (seq tools))
          mode (slurp-or "mode" "mock")
          mbytes (nbytes (json/generate-string msgs))
          tbytes (if tools (nbytes (json/generate-string tools)) 0)
          ptok (quot (+ mbytes tbytes) 3)
          base {:ts (System/currentTimeMillis) :kind (if main? "main" "aux") :n_messages (count msgs)
                :messages_bytes mbytes :tools_bytes tbytes :n_tools (count tools) :prompt_tokens ptok
                :system_bytes (nbytes (text-of (:content (first msgs))))
                :sys_head (let [t (text-of (:content (first msgs)))] (subs t 0 (min 80 (count t))))
                :max_tokens (or (:max_tokens body) (:max_completion_tokens body))
                :roles (str/join "" (map #(first (:role %)) msgs))
                :mode mode :label (slurp-or "label" "")
                :th (format "%08x" (hash (json/generate-string tools)))
                :mh (mapv #(format "%08x" (hash (json/generate-string %))) msgs)
                :mb (mapv #(nbytes (json/generate-string %)) msgs)}]
      (if main?
        (let [r (main-reply msgs (mapv #(get-in % [:function :name]) tools))]
          (spit (io/file sdir "last-main.json") raw)
          (when (= "1" (slurp-or "dump_tools" "0")) (spit (io/file sdir "tool-names.json") (json/generate-string (mapv #(get-in % [:function :name]) tools))))
          (log! (assoc base :result (if (:tool r) (str "tool:" (get-in r [:tool :name])) "text")))
          (completion (:model body) r (:stream body) ptok))
        (let [n (count (filter #(str/starts-with? (.getName %) "aux-") (.listFiles (io/file sdir))))
              _ (spit (io/file sdir (format "aux-%03d.json" (inc n))) raw)
              r (case mode "fail" {:error "simulated failure"} "codex" (codex-summary msgs "aux") {:text (mock-summary msgs)})]
          (log! (assoc base :result (if (:error r) (:error r) "ok") :out_bytes (nbytes (:text r))))
          (if (:error r)
            {:status 500 :headers {"Content-Type" "application/json"}
             :body (json/generate-string {:error {:message (:error r) :type "server_error"}})}
            (completion (:model body) r (:stream body) ptok)))))
    :else {:status 404 :body "not found"}))
(srv/run-server handler {:port port :ip "127.0.0.1"})
(println "mock2 listening on" port)
@(promise)
