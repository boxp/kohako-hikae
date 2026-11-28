#!/usr/bin/env bb
;; cache_metrics.bb STATE_DIR... : input split into "same prefix as the previous conversation request" (cache-read stand-in)
;; and the rest (new input), per arm. token = bytes / 3. Auxiliary (summary) calls count fully as new input.
;; A "prefix break" is a request whose shared prefix is shorter than the whole previous request.
(require '[cheshire.core :as json] '[clojure.java.io :as io] '[clojure.string :as str])
(defn rows [d] (with-open [r (io/reader (io/file d "requests.jsonl"))] (mapv #(json/parse-string % true) (line-seq r))))
(defn shared [prev cur]
  (if (and prev (= (:th prev) (:th cur)))
    (let [n (count (take-while true? (map = (:mh prev) (:mh cur))))]
      [n (+ (:tools_bytes cur) (reduce + (take n (:mb cur))))])
    [0 0]))
(doseq [d *command-line-args*]
  (let [rs (rows d) main (filter #(= "main" (:kind %)) rs) aux (filter #(= "aux" (:kind %)) rs)
        tot (fn [r] (+ (:tools_bytes r) (reduce + (:mb r))))
        steps (map (fn [p c] (let [[n b] (shared p c)] {:tot (tot c) :hit b :break (and p (< n (count (:mh p))))}))
                   (cons nil main) main)
        t (reduce + (map :tot steps)) h (reduce + (map :hit steps))
        auxb (reduce + (map #(+ (:messages_bytes %) (:tools_bytes %)) aux))
        big-aux (filter #(> (:messages_bytes %) 6000) aux)
        k #(format "%,d" (long (/ % 3)))]
    (println (str/join " | " [(.getName (io/file d)) (str "main_calls=" (count main)) (str "input=" (k t)) (str "same_prefix=" (k h))
                             (str "new_input=" (k (- t h))) (str "prefix_breaks=" (count (filter :break steps)))
                             (str "aux_calls=" (count aux) "(summary " (count big-aux) ")") (str "aux_input=" (k auxb))
                             (str "new+aux=" (k (+ (- t h) auxb))) (str "max_call=" (k (apply max (map :tot steps))))]))))
