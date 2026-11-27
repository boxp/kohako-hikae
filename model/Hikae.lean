/-
  kohako-hikae の小さな模型（仕様: vault `Projects/kohako-hikae/spec.md` の規則 S1〜S3・S6・M1〜M5）。

  扱うもの: 発言 3 件の読み取り（秘密の語の無い版・語を含む版）、控えの行（鍵 2 つ）、圧縮の通知、ターンの開始。
  状態が持つのは「どの発言を読んだか」と「どの発言に秘密の印が付いたか」。控えの行は、そこから毎回作る
  （印の無い、読んだ発言だけをまとめる）。
  扱わないもの: byte の上限と行の切り捨て、時刻の無い発言、会話の乗り換え（ID が変わる圧縮）、
  抜き出しの規則（何が秘密の語か）、hook の途中での異常終了、複数の process が本当に同時に動く場合。
-/
namespace Hikae

inductive Msg where
  | m0 | m1 | m2
  deriving DecidableEq, Repr

/-- 控えの 1 行: 最初に現れた発言の時刻と、最後に現れた発言の時刻。 -/
abbrev Row := Option (Nat × Nat)

structure St where
  seen0 : Bool
  seen1 : Bool
  seen2 : Bool
  taint0 : Bool
  taint1 : Bool
  taint2 : Bool
  pending : Bool
  compactions : Nat
  injections : Nat
  deriving DecidableEq, Repr

def init : St := ⟨false, false, false, false, false, false, false, 0, 0⟩

inductive Op where
  | scan (m : Msg)    -- 発言 m の、秘密の語の無い版を読む
  | taint (m : Msg)   -- 発言 m の、秘密の語を含む版を読む
  | compact
  | turn
  deriving DecidableEq, Repr

/-- 発言 m の時刻。発言ごとに固定。 -/
def timeOf : Msg → Nat
  | .m0 => 100
  | .m1 => 200
  | .m2 => 300

/-- 発言 m に鍵 A / B が出るか。発言 0 は A だけ、1 は両方、2 は B だけ。 -/
def hasA : Msg → Bool
  | .m2 => false
  | _ => true
def hasB : Msg → Bool
  | .m0 => false
  | _ => true

def seenOf (s : St) : Msg → Bool
  | .m0 => s.seen0
  | .m1 => s.seen1
  | .m2 => s.seen2

def taintOf (s : St) : Msg → Bool
  | .m0 => s.taint0
  | .m1 => s.taint1
  | .m2 => s.taint2

/-- 控えに数える発言: 読んでいて、印が無い。 -/
def live (s : St) (m : Msg) : Bool := seenOf s m && !taintOf s m

def see (r : Row) (t : Nat) : Row :=
  match r with
  | none => some (t, t)
  | some (f, l) => some (min f t, max l t)

def seeIf (b : Bool) (r : Row) (t : Nat) : Row := if b then see r t else r

/-- 控えの行は保存しない。印の無い、読んだ発言から毎回作る。 -/
def rowOf (has : Msg → Bool) (s : St) : Row :=
  seeIf (live s .m2 && has .m2)
    (seeIf (live s .m1 && has .m1)
      (seeIf (live s .m0 && has .m0) none (timeOf .m0)) (timeOf .m1)) (timeOf .m2)

def rowA (s : St) : Row := rowOf hasA s
def rowB (s : St) : Row := rowOf hasB s

def anyTaint (s : St) : Bool := s.taint0 || s.taint1 || s.taint2

/-- 添えるものがあるか: 行が 1 つでもある、または秘密の印が 1 つでもある（「記載あり」の 1 行を添える）。 -/
def nonEmpty (s : St) : Bool := (rowA s).isSome || (rowB s).isSome || anyTaint s

/-- ターンの開始で控えを添えるか。 -/
def injects (s : St) : Bool := s.pending && nonEmpty s

def setSeen (s : St) : Msg → St
  | .m0 => { s with seen0 := true }
  | .m1 => { s with seen1 := true }
  | .m2 => { s with seen2 := true }

def setTaint (s : St) : Msg → St
  | .m0 => { s with taint0 := true }
  | .m1 => { s with taint1 := true }
  | .m2 => { s with taint2 := true }

/-- 発言 m を読まなかったことにした状態（S6 の定理で比べる相手）。 -/
def forget (s : St) : Msg → St
  | .m0 => { s with seen0 := false }
  | .m1 => { s with seen1 := false }
  | .m2 => { s with seen2 := false }

def step (s : St) : Op → St
  | .scan m => setSeen s m
  | .taint m => setTaint s m
  | .compact => { s with pending := true, compactions := s.compactions + 1 }
  | .turn => { s with pending := false, injections := if injects s then s.injections + 1 else s.injections }

def run (s : St) (ops : List Op) : St := ops.foldl step s

/-! ## 控えの行（S1〜S3） -/

/-- S1: 同じ発言を続けて何度読んでも、1 回読んだのと同じ。 -/
theorem scan_idem (s : St) (m : Msg) : step (step s (.scan m)) (.scan m) = step s (.scan m) := by
  cases m <;> rfl

/-- S2: 2 つの発言は、どちらを先に読んでも同じ結果になる。 -/
theorem scan_comm (s : St) (m n : Msg) :
    step (step s (.scan m)) (.scan n) = step (step s (.scan n)) (.scan m) := by
  cases m <;> cases n <;> rfl

/-- S3: 一度できた行は、語の無い版の読み取り・圧縮の通知・ターンの開始では消えない。 -/
theorem rows_kept_scan (s : St) (m : Msg) :
    ((rowA s).isSome = true → (rowA (step s (.scan m))).isSome = true) ∧
    ((rowB s).isSome = true → (rowB (step s (.scan m))).isSome = true) := by
  obtain ⟨a, b, c, d, e, f, p, k, i⟩ := s
  cases m <;> cases a <;> cases b <;> cases c <;> cases d <;> cases e <;> cases f <;>
    simp [rowA, rowB, rowOf, live, seenOf, taintOf, seeIf, see, step, setSeen, hasA, hasB, timeOf]

theorem rows_same_compact (s : St) : rowA (step s .compact) = rowA s ∧ rowB (step s .compact) = rowB s :=
  ⟨rfl, rfl⟩

theorem rows_same_turn (s : St) : rowA (step s .turn) = rowA s ∧ rowB (step s .turn) = rowB s :=
  ⟨rfl, rfl⟩

/-! ## 秘密の印（S6） -/

/-- S6: 印を付けた直後の行は、その発言を読まなかった時の行と同じ（前に取った値も行から消える）。 -/
theorem taint_erases (s : St) (m : Msg) :
    rowA (step s (.taint m)) = rowA (forget s m) ∧ rowB (step s (.taint m)) = rowB (forget s m) := by
  obtain ⟨a, b, c, d, e, f, p, k, i⟩ := s
  cases m <;> cases a <;> cases b <;> cases c <;> cases d <;> cases e <;> cases f <;>
    simp [rowA, rowB, rowOf, live, seenOf, taintOf, seeIf, see, step, setTaint, forget, hasA, hasB, timeOf]

/-- S6: 印の付いた発言は、その後どの版を読んでも行を変えない。 -/
theorem tainted_scan_changes_nothing (s : St) (m : Msg) (h : taintOf s m = true) :
    rowA (step s (.scan m)) = rowA s ∧ rowB (step s (.scan m)) = rowB s := by
  obtain ⟨a, b, c, d, e, f, p, k, i⟩ := s
  cases m <;> simp [taintOf] at h <;> subst h <;>
    simp [rowA, rowB, rowOf, live, seenOf, taintOf, seeIf, step, setSeen]

/-- S6: 印は、どの操作でも消えない。 -/
theorem taint_stays (s : St) (op : Op) (m : Msg) (h : taintOf s m = true) : taintOf (step s op) m = true := by
  cases op with
  | scan n => cases n <;> cases m <;> exact h
  | taint n => cases n <;> cases m <;> first | exact h | rfl
  | compact => cases m <;> exact h
  | turn => cases m <;> exact h

theorem taint_stays_run (s : St) (ops : List Op) (m : Msg) (h : taintOf s m = true) :
    taintOf (run s ops) m = true := by
  induction ops generalizing s with
  | nil => exact h
  | cons op ops ih => exact ih _ (taint_stays s op m h)

/-- S6: 印の付いた発言は、その後どんな操作が続いても控えに数えない。 -/
theorem tainted_never_live (s : St) (ops : List Op) (m : Msg) (h : taintOf s m = true) :
    live (run s ops) m = false := by
  simp [live, taint_stays_run s ops m h]

/-- S1（印）: 同じ発言の語を含む版を何度読んでも同じ。 -/
theorem taint_idem (s : St) (m : Msg) : step (step s (.taint m)) (.taint m) = step s (.taint m) := by
  cases m <;> rfl

/-- S2（印）: 語の無い版と語を含む版は、どちらを先に読んでも同じ（同じ発言でも、別の発言でも）。 -/
theorem scan_taint_comm (s : St) (m n : Msg) :
    step (step s (.scan m)) (.taint n) = step (step s (.taint n)) (.scan m) := by
  cases m <;> cases n <;> rfl

theorem taint_comm (s : St) (m n : Msg) :
    step (step s (.taint m)) (.taint n) = step (step s (.taint n)) (.taint m) := by
  cases m <;> cases n <;> rfl

/-! ## 印と添付（M1〜M5） -/

/-- M1: 圧縮の通知は印を付ける。何回続けて届いても印は「あり」のまま。 -/
theorem compact_sets (s : St) : (step s .compact).pending = true := rfl

/-- M2: ターンの開始は、添えても添えなくても印を消す。 -/
theorem turn_clears (s : St) : (step s .turn).pending = false := rfl

/-- M3: 続けて 2 回ターンが始まっても、2 回目は添えない。 -/
theorem no_double (s : St) : injects (step s .turn) = false := by
  simp [injects, step]

theorem scan_keeps_pending (s : St) (m : Msg) : (step s (.scan m)).pending = s.pending := by
  cases m <;> rfl

/-- M4: 圧縮の通知のあと、語の無い版の読み取りが何回はさまっても、控えが 1 行でもあれば次のターンで添える。 -/
theorem scans_keep_pending (s : St) (ms : List Msg) :
    (run s (ms.map .scan)).pending = s.pending := by
  induction ms generalizing s with
  | nil => rfl
  | cons m ms ih => simp only [List.map_cons, run, List.foldl_cons] at *; rw [ih]; exact scan_keeps_pending s m

theorem anyTaint_scan (s : St) (m : Msg) : anyTaint (step s (.scan m)) = anyTaint s := by
  cases m <;> rfl

theorem scans_keep_nonEmpty (s : St) (ms : List Msg) (h : nonEmpty s = true) :
    nonEmpty (run s (ms.map .scan)) = true := by
  induction ms generalizing s with
  | nil => exact h
  | cons m ms ih =>
    simp only [List.map_cons, run, List.foldl_cons] at *
    apply ih
    have k := rows_kept_scan s m
    simp only [nonEmpty, Bool.or_eq_true] at *
    rw [anyTaint_scan]
    cases h with
    | inl ab =>
      cases ab with
      | inl a => exact Or.inl (Or.inl (k.1 a))
      | inr b => exact Or.inl (Or.inr (k.2 b))
    | inr t => exact Or.inr t

theorem compact_then_turn_injects (s : St) (ms : List Msg) (h : nonEmpty s = true) :
    injects (run (step s .compact) (ms.map .scan)) = true := by
  have p := scans_keep_pending (step s .compact) ms
  have n := scans_keep_nonEmpty (step s .compact) ms h
  simp only [injects, Bool.and_eq_true]
  exact ⟨by rw [p]; rfl, n⟩

/-- M5 の不変条件: 添えた回数 + (印があれば 1) ≤ 圧縮の通知の回数。 -/
def inv (s : St) : Prop := s.injections + (if s.pending then 1 else 0) ≤ s.compactions

theorem inv_step (s : St) (op : Op) (h : inv s) : inv (step s op) := by
  cases op with
  | scan m => cases m <;> exact h
  | taint m => cases m <;> exact h
  | compact =>
    simp only [inv, step] at *
    cases hp : s.pending <;> simp [hp] at h ⊢ <;> omega
  | turn =>
    simp only [inv, step] at *
    cases hp : s.pending <;> simp [hp, injects] at h ⊢
    · exact h
    · cases nonEmpty s <;> simp <;> omega

theorem inv_run (s : St) (ops : List Op) (h : inv s) : inv (run s ops) := by
  induction ops generalizing s with
  | nil => exact h
  | cons op ops ih => exact ih _ (inv_step s op h)

/-- M5: どんな順序でも、添えた回数は圧縮の通知の回数を超えない（1 回の圧縮につき高々 1 回）。 -/
theorem injections_le_compactions (ops : List Op) : (run init ops).injections ≤ (run init ops).compactions := by
  have h := inv_run init ops (by simp [inv, init])
  simp only [inv] at h
  omega

/-! ## 手順の生成（実装との照合用） -/

def msgIdx : Msg → Nat
  | .m0 => 0
  | .m1 => 1
  | .m2 => 2

def opName : Op → String
  | .scan m => s!"S{msgIdx m}"
  | .taint m => s!"X{msgIdx m}"
  | .compact => "C"
  | .turn => "T"

def rowStr : Row → String
  | none => "-"
  | some (f, l) => s!"{f}:{l}"

def taintStr (s : St) : String :=
  (if s.taint0 then "0" else "") ++ (if s.taint1 then "1" else "") ++ (if s.taint2 then "2" else "")

/-- ターンの開始で添えるもの（鍵 A・B、秘密の記載 X。添えないなら "-"）。 -/
def turnOut (s : St) : String :=
  if injects s then
    (if (rowA s).isSome then "A" else "") ++ (if (rowB s).isSome then "B" else "") ++ (if anyTaint s then "X" else "")
  else "-"

/-- 1 本の手順: 操作の並び、各ターンの開始で添えたもの、最後の状態（X は印の付いた発言）。 -/
def traceLine (ops : List Op) : String :=
  let (s, outs) := ops.foldl (fun (acc : St × List String) op =>
    let (s, outs) := acc
    let outs := match op with
      | .turn => outs ++ [turnOut s]
      | _ => outs
    (step s op, outs)) (init, [])
  String.intercalate " " (ops.map opName) ++ "|" ++ String.intercalate "," outs ++ "|" ++
    s!"A={rowStr (rowA s)} B={rowStr (rowB s)} X={taintStr s} P={if s.pending then 1 else 0} C={s.compactions} I={s.injections}"

def allOps : List Op :=
  [.scan .m0, .scan .m1, .scan .m2, .taint .m0, .taint .m1, .taint .m2, .compact, .turn]

def seqs : Nat → List (List Op)
  | 0 => [[]]
  | n + 1 => (seqs n).flatMap fun xs => allOps.map fun o => xs ++ [o]

def allTraces (depth : Nat) : List String :=
  (List.range (depth + 1)).flatMap fun n => (seqs n).map traceLine

end Hikae

def main (args : List String) : IO Unit := do
  let depth := (args.head? >>= String.toNat?).getD 5
  for l in Hikae.allTraces depth do
    IO.println l
