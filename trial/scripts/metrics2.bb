;; metrics2.bb STATE_DIR ARM... : per-arm totals from the stand-in server's request log.
;; "tok" is the stand-in's token proxy: (messages bytes + tools bytes) / 3.
(require '[cheshire.core :as json] '[clojure.string :as str] '[clojure.java.io :as io])
(defn rows [f] (map #(json/parse-string % true) (line-seq (io/reader f))))
(defn turn [r] (some-> (re-find #"-t(\d+)$" (:label r)) second parse-long))
(defn sum [xs] (reduce + 0 xs))
(let [[sdir & arms] *command-line-args*
      lo (parse-long (or (System/getenv "FROM") "1"))
      hi (parse-long (or (System/getenv "TO") "100000"))]
  (doseq [arm arms]
    (let [rs (filter #(when-let [t (turn %)] (<= lo t hi)) (rows (io/file sdir arm "requests.jsonl")))
          main (filter #(= "main" (:kind %)) rs)
          aux (filter #(= "aux" (:kind %)) rs)
          okaux (filter #(= "ok" (:result %)) aux)
          by-turn (group-by turn main)
          firsts (into (sorted-map) (map (fn [[t xs]] [t (:prompt_tokens (first xs))]) by-turn))
          aux-turns (frequencies (map turn aux))
          mtok (sum (map :prompt_tokens main))
          atok (sum (map :prompt_tokens aux))
          aout (quot (sum (map #(or (:out_bytes %) 0) aux)) 3)]
      (println "==" arm "turns" lo "-" hi)
      (println " main calls" (count main) " main input tok" mtok " avg/call" (quot mtok (max 1 (count main)))
               " max call" (apply max 0 (map :prompt_tokens main)))
      (println " fixed part per call: system bytes" (:system_bytes (first main)) " tools bytes" (:tools_bytes (first main)) " n_tools" (:n_tools (first main)))
      (println " aux calls" (count aux) "(ok" (count okaux) ")  aux input tok" atok " aux output tok" aout
               " avg aux input" (quot atok (max 1 (count aux))) " max aux input" (apply max 0 (map :prompt_tokens aux)))
      (println " total input tok (main+aux)" (+ mtok atok) " total calls" (+ (count main) (count aux)))
      (println " turns with aux calls:" (pr-str (into (sorted-map) aux-turns)))
      (println " first-call tok at turns:" (str/join " " (for [t (range (max lo 10) (inc (min hi (or (last (keys firsts)) 0))) 10)] (str "t" t "=" (get firsts t)))))
      (println " first-call tok min/max over turns >=40:" (let [v (vals (filter #(>= (key %) 40) firsts))] (if (seq v) [(apply min v) (apply max v)] []))))))
