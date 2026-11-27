/-
  kohako-hikae の小さな模型（仕様: vault `Projects/kohako-hikae/spec.md` の規則 S1〜S3・M1〜M5）。

  扱うもの: 控えの行（鍵 2 つ）、発言 3 件の読み取り、圧縮の通知、ターンの開始。
  扱わないもの: byte の上限と行の切り捨て、時刻の無い発言、会話の乗り換え（ID が変わる圧縮）、
  hook の途中での異常終了、複数の process が本当に同時に動く場合。
-/
namespace Hikae

/-- 控えの 1 行: 最初に現れた発言の時刻と、最後に現れた発言の時刻。 -/
abbrev Row := Option (Nat × Nat)

structure St where
  rowA : Row
  rowB : Row
  pending : Bool
  compactions : Nat
  injections : Nat
  deriving DecidableEq, Repr

def init : St := ⟨none, none, false, 0, 0⟩

inductive Op where
  | scan (m : Fin 3)
  | compact
  | turn
  deriving DecidableEq, Repr

/-- 発言 m の時刻。発言ごとに固定。 -/
def timeOf (m : Fin 3) : Nat := (m.val + 1) * 100

/-- 発言 m に鍵 A / B が出るか。発言 0 は A だけ、1 は両方、2 は B だけ。 -/
def hasA (m : Fin 3) : Bool := m.val ≤ 1
def hasB (m : Fin 3) : Bool := 1 ≤ m.val

def see (r : Row) (t : Nat) : Row :=
  match r with
  | none => some (t, t)
  | some (f, l) => some (min f t, max l t)

def seeIf (b : Bool) (r : Row) (t : Nat) : Row := if b then see r t else r

def nonEmpty (s : St) : Bool := s.rowA.isSome || s.rowB.isSome

/-- ターンの開始で控えを添えるか。 -/
def injects (s : St) : Bool := s.pending && nonEmpty s

def step (s : St) : Op → St
  | .scan m => { s with rowA := seeIf (hasA m) s.rowA (timeOf m), rowB := seeIf (hasB m) s.rowB (timeOf m) }
  | .compact => { s with pending := true, compactions := s.compactions + 1 }
  | .turn => { s with pending := false, injections := if injects s then s.injections + 1 else s.injections }

def run (s : St) (ops : List Op) : St := ops.foldl step s

/-! ## 控えの行（S1〜S3） -/

theorem see_idem (r : Row) (t : Nat) : see (see r t) t = see r t := by
  cases r with
  | none => simp [see]
  | some p => obtain ⟨f, l⟩ := p; simp [see]

theorem see_comm (r : Row) (t u : Nat) : see (see r t) u = see (see r u) t := by
  cases r with
  | none => simp [see]; constructor <;> omega
  | some p => obtain ⟨f, l⟩ := p; simp [see]; constructor <;> omega

theorem seeIf_idem (b : Bool) (r : Row) (t : Nat) : seeIf b (seeIf b r t) t = seeIf b r t := by
  cases b <;> simp [seeIf, see_idem]

theorem seeIf_comm (b c : Bool) (r : Row) (t u : Nat) :
    seeIf c (seeIf b r t) u = seeIf b (seeIf c r u) t := by
  cases b <;> cases c <;> simp [seeIf, see_comm]

/-- S1: 同じ発言を続けて何度読んでも、1 回読んだのと同じ。 -/
theorem scan_idem (s : St) (m : Fin 3) : step (step s (.scan m)) (.scan m) = step s (.scan m) := by
  simp [step, seeIf_idem]

/-- S2: 2 つの発言は、どちらを先に読んでも同じ結果になる。 -/
theorem scan_comm (s : St) (m n : Fin 3) :
    step (step s (.scan m)) (.scan n) = step (step s (.scan n)) (.scan m) := by
  simp [step, seeIf_comm]

theorem see_isSome (r : Row) (t : Nat) : (see r t).isSome = true := by
  cases r with
  | none => simp [see]
  | some p => obtain ⟨f, l⟩ := p; simp [see]

theorem seeIf_keeps (b : Bool) (r : Row) (t : Nat) (h : r.isSome = true) : (seeIf b r t).isSome = true := by
  cases b <;> simp [seeIf, h, see_isSome]

/-- S3: 一度できた行は、どの操作でも消えない。 -/
theorem rows_kept (s : St) (op : Op) :
    (s.rowA.isSome = true → (step s op).rowA.isSome = true) ∧
    (s.rowB.isSome = true → (step s op).rowB.isSome = true) := by
  cases op with
  | scan m => exact ⟨fun h => seeIf_keeps _ _ _ h, fun h => seeIf_keeps _ _ _ h⟩
  | compact => exact ⟨id, id⟩
  | turn => exact ⟨id, id⟩

/-! ## 印と添付（M1〜M5） -/

/-- M1: 圧縮の通知は印を付ける。何回続けて届いても印は「あり」のまま。 -/
theorem compact_sets (s : St) : (step s .compact).pending = true := rfl

/-- M2: ターンの開始は、添えても添えなくても印を消す。 -/
theorem turn_clears (s : St) : (step s .turn).pending = false := rfl

/-- M3: 続けて 2 回ターンが始まっても、2 回目は添えない。 -/
theorem no_double (s : St) : injects (step s .turn) = false := by
  simp [injects, step]

/-- M4: 圧縮の通知のあと、読み取りが何回はさまっても、控えが 1 行でもあれば次のターンで添える。 -/
theorem scans_keep_pending (s : St) (ms : List (Fin 3)) :
    (run s (ms.map .scan)).pending = s.pending := by
  induction ms generalizing s with
  | nil => rfl
  | cons m ms ih => simp only [List.map_cons, run, List.foldl_cons] at *; rw [ih]; rfl

theorem scans_keep_nonEmpty (s : St) (ms : List (Fin 3)) (h : nonEmpty s = true) :
    nonEmpty (run s (ms.map .scan)) = true := by
  induction ms generalizing s with
  | nil => exact h
  | cons m ms ih =>
    simp only [List.map_cons, run, List.foldl_cons] at *
    apply ih
    have k := rows_kept s (.scan m)
    simp only [nonEmpty, Bool.or_eq_true] at *
    cases h with
    | inl a => exact Or.inl (k.1 a)
    | inr b => exact Or.inr (k.2 b)

theorem compact_then_turn_injects (s : St) (ms : List (Fin 3)) (h : nonEmpty s = true) :
    injects (run (step s .compact) (ms.map .scan)) = true := by
  have p := scans_keep_pending (step s .compact) ms
  have n := scans_keep_nonEmpty (step s .compact) ms (by simpa [nonEmpty, step] using h)
  simp only [injects, Bool.and_eq_true]
  exact ⟨by rw [p]; rfl, n⟩

/-- M5 の不変条件: 添えた回数 + (印があれば 1) ≤ 圧縮の通知の回数。 -/
def inv (s : St) : Prop := s.injections + (if s.pending then 1 else 0) ≤ s.compactions

theorem inv_step (s : St) (op : Op) (h : inv s) : inv (step s op) := by
  cases op with
  | scan m => exact h
  | compact =>
    simp only [inv, step] at *
    cases hp : s.pending <;> simp [hp] at h ⊢ <;> omega
  | turn =>
    obtain ⟨a, b, p, c, i⟩ := s
    simp only [inv, step, injects] at *
    cases p <;> simp at h ⊢
    · exact h
    · cases nonEmpty ⟨a, b, true, c, i⟩ <;> simp <;> omega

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

def opName : Op → String
  | .scan m => s!"S{m.val}"
  | .compact => "C"
  | .turn => "T"

def rowStr : Row → String
  | none => "-"
  | some (f, l) => s!"{f}:{l}"

/-- ターンの開始で添える鍵（添えないなら "-"）。 -/
def turnOut (s : St) : String :=
  if injects s then
    (if s.rowA.isSome then "A" else "") ++ (if s.rowB.isSome then "B" else "")
  else "-"

/-- 1 本の手順: 操作の並び、各ターンの開始で添えたもの、最後の状態。 -/
def traceLine (ops : List Op) : String :=
  let (s, outs) := ops.foldl (fun (acc : St × List String) op =>
    let (s, outs) := acc
    let outs := match op with
      | .turn => outs ++ [turnOut s]
      | _ => outs
    (step s op, outs)) (init, [])
  String.intercalate " " (ops.map opName) ++ "|" ++ String.intercalate "," outs ++ "|" ++
    s!"A={rowStr s.rowA} B={rowStr s.rowB} P={if s.pending then 1 else 0} C={s.compactions} I={s.injections}"

def allOps : List Op := [.scan 0, .scan 1, .scan 2, .compact, .turn]

def seqs : Nat → List (List Op)
  | 0 => [[]]
  | n + 1 => (seqs n).flatMap fun xs => allOps.map fun o => xs ++ [o]

def allTraces (depth : Nat) : List String :=
  (List.range (depth + 1)).flatMap fun n => (seqs n).map traceLine

end Hikae

def main (args : List String) : IO Unit := do
  let depth := (args.head? >>= String.toNat?).getD 6
  for l in Hikae.allTraces depth do
    IO.println l
