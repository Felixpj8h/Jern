

import type { Adjustment, Tracking } from '../workout/calisthenics';
import type { SetType } from './setTypes';

export type Exercise = {
    tracking?: Tracking | null;
    id: number;
    name: string;
    equipment: string;
    primary_muscle?: string | null;
    secondary_muscles?: string[];
    muscle_group?: string | null;
};

export type Item = {
    tracking?: Tracking | null;
    target_seconds?: number | null;
    exercise_id?: number;
    cached_exercise_id?: number;
    exercise?: Exercise;
    name: string;
    primary_muscle?: string | null;
    secondary_muscles?: string[];
    muscle_group?: string | null;
    planned_sets?: number;
    target_reps?: number;
    target_reps_min?: number;
    target_reps_max?: number;
    target_weight?: number;
    rest_seconds?: number;
    /** Routine only: one set type per planned set. Missing entries are normal sets. */
    set_types?: SetType[];
    note?: string;
    superset_id?: string | null;
    planned?: {
        exercise_id?: number;
        cached_exercise_id?: number;
        name: string;
        primary_muscle?: string | null;
        secondary_muscles?: string[];
        muscle_group?: string | null;
    };
    sets?: {
        calisthenics?: Adjustment;
        completed?: boolean;
        is_warmup?: boolean;
        set_type?: SetType;
        weight: number;
        reps: number;
        exertion?: number;
    }[];
};

export type ExerciseProgress = { exercise: Exercise; sessions: { workout_id: number; performed_on: string; workout_name: string; sets: { calisthenics?: Adjustment; weight: number; reps: number; exertion?: number | null; set_type?: SetType }[]; volume: number; best_weight: number; estimated_1rm: number }[]; personal_best_weight: number; personal_best_1rm: number };
