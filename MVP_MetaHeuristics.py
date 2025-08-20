# =============================================================================
# --- LIBRARIES ---
# =============================================================================
import pandas as pd
from haversine import haversine, Unit
import random
import math
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d import Axes3D
import numpy as np
import sys
from collections import defaultdict
import time

# PuLP is an optional dependency for the e-Constraint method
try:
    from pulp import LpProblem, LpVariable, lpSum, LpMinimize, LpMaximize, value
    PULP_AVAILABLE = True
except ImportError:
    PULP_AVAILABLE = False

# =============================================================================
# --- SECTION 1: FUZZY NUMBER HANDLING ---
# =============================================================================
class FuzzyNumber:
    """
    A class to represent a triangular fuzzy number (a, m, b)
    and handle its defuzzification.
    """
    def __init__(self, a, m, b):
        self.a = float(a)  # Minimum value
        self.m = float(m)  # Most likely value
        self.b = float(b)  # Maximum value

    def get_value(self, mode='mean'):
        """
        Returns a crisp value from the fuzzy number based on the mode.
        - 'min': Returns the minimum value (a).
        - 'mean': Returns the expected value (a+m+b)/3.
        - 'max': Returns the maximum value (b).
        """
        if mode == 'min':
            return self.a
        elif mode == 'max':
            return self.b
        elif mode == 'mean':
            return (self.a + self.m + self.b) / 3
        else:
            print(f"Warning: Invalid mode '{mode}'. Defaulting to 'mean'.")
            return (self.a + self.m + self.b) / 3

    def __repr__(self):
        return f"({self.a}, {self.m}, {self.b})"

# =============================================================================
# --- SECTION 2: DATA MANAGEMENT ---
# =============================================================================
class DataManager:
    """
    Handles all data loading and preparation from the specified Excel file.
    MODIFIED to handle fuzzy numbers for demand and rates and routing params.
    """
    def __init__(self, file_path):
        self.file_path = file_path
        self.params = {}

    def load_all_data(self, demand_mode='mean'):
        """
        Orchestrates the loading of all data from the Excel file and returns
        a single 'params' dictionary compatible with the algorithms.
        """
        print(f"1. Reading all data from '{self.file_path}' with mode '{demand_mode}'...")
        self.params['demand_mode'] = demand_mode
        try:
            self._read_locations_and_sets()
            self._calculate_distances()
            self._read_demand()
            self._read_capacities()
            self._read_fixed_costs()
            self._read_unit_costs()
            self._read_rates()
            self._read_emissions()
            self._read_routing_params()      # <-- NEW
            self._set_assumed_parameters()   # keep defaults / derived
            print("...Data loading complete.\n")
            return self.params
        except FileNotFoundError:
            print(f"FATAL ERROR: The data file was not found at '{self.file_path}'")
            print("Please ensure the Excel file is in the same directory or provide the full path.")
            sys.exit(1)
        except (KeyError, ValueError) as e:
            print(f"FATAL ERROR: A column/sheet name was not found or data is malformed: {e}")
            print("Please check that your Excel file's structure and names match the expected format.")
            sys.exit(1)
        except Exception as e:
            print(f"FATAL ERROR: An unexpected error occurred while reading the Excel file: {e}")
            sys.exit(1)

    def _parse_tuple(self, s):
        """Helper function to parse string tuples '(a,m,b)' into numbers."""
        if isinstance(s, (int, float)):
            return s, s, s
        try:
            cleaned = str(s).strip().strip('()')
            parts = []
            for part in cleaned.replace(' ', '').split(','):
                if part:
                    parts.append(part)
            if len(parts) != 3:
                temp_parts = cleaned.replace(' ', '').split('.')
                if len(temp_parts) == 4:
                    parts = [temp_parts[0] + '.' + temp_parts[1],
                             temp_parts[2],
                             temp_parts[3]]
                elif len(temp_parts) == 3 and all(len(p) <= 2 for p in temp_parts[1:]):
                    parts = [temp_parts[0], temp_parts[1], temp_parts[2]]
            if len(parts) != 3:
                raise ValueError(f"Expected 3 values, got {len(parts)}")
            return tuple(float(x.strip()) for x in parts)
        except (ValueError, AttributeError) as e:
            raise ValueError(f"Could not parse '{s}' as a fuzzy number tuple. Error: {e}")

    def _read_locations_and_sets(self):
        df = pd.read_excel(self.file_path, sheet_name='Locations')
        self.params['all_locations'] = {row['LocationID']: (row['Latitude'], row['Longitude']) for _, row in df.iterrows()}
        def get_ids(facility_type): return df[df['Type'] == facility_type]['LocationID'].tolist()
        self.params['M'], self.params['W'], self.params['R'] = get_ids('M'), get_ids('W'), get_ids('R')
        self.params['I'], self.params['C'], self.params['P'], self.params['N'] = get_ids('I'), get_ids('C'), get_ids('P'), get_ids('N')

    def _calculate_distances(self):
        all_nodes = (self.params['M'] + self.params['W'] + self.params['R'] +
                     self.params['I'] + self.params['C'] + self.params['P'] + self.params['N'])
        self.params['Dis_ab'] = {
            (n1, n2): haversine(self.params['all_locations'][n1],
                                self.params['all_locations'][n2],
                                unit=Unit.KILOMETERS) if n1 != n2 else 0
            for n1 in all_nodes for n2 in all_nodes
        }

    def _read_demand(self):
        df = pd.read_excel(self.file_path, sheet_name='Demand')
        self.params['D_ik'] = {}
        for _, row in df.iterrows():
            key = (row['CustomerID'], row['ProductID'])
            a, m, b = self._parse_tuple(row['Demand'])
            self.params['D_ik'][key] = FuzzyNumber(a, m, b)
        self.params['K'] = sorted(list(df['ProductID'].unique()))

    def _read_capacities(self):
        df = pd.read_excel(self.file_path, sheet_name='Capacity')
        self.params['Cap_m'] = df[df["Location Type"] == "Manufacturer"].set_index("ID")["Capacity"].to_dict()
        self.params['Cap_w'] = df[df["Location Type"] == "Warehouse"].set_index("ID")["Capacity"].to_dict()
        self.params['Cap_r'] = df[df["Location Type"] == "Retailer"].set_index("ID")["Capacity"].to_dict()
        self.params['Cap_c'] = df[df["Location Type"] == "Collection"].set_index("ID")["Capacity"].to_dict()
        self.params['Cap_p'] = df[df["Location Type"] == "Repair Center"].set_index("ID")["Capacity"].to_dict()

    def _read_fixed_costs(self):
        df = pd.read_excel(self.file_path, sheet_name='Fixed_Setup_Cost')
        self.params['F_w'] = df[df["Facility Type"] == "Warehouse"].set_index("ID")["Fixed Setup Cost"].to_dict()
        self.params['F_c'] = df[df["Facility Type"] == "Collection Center"].set_index("ID")["Fixed Setup Cost"].to_dict()
        self.params['F_p'] = df[df["Facility Type"] == "Repair Center"].set_index("ID")["Fixed Setup Cost"].to_dict()

    def _read_unit_costs(self):
        df = pd.read_excel(self.file_path, sheet_name='Cost')
        self.params['C_ship_k'] = dict(zip(df["Product"], df["c_ship"]))
        self.params['C_rt_k'] = dict(zip(df["Product"], df["c_rt"]))
        self.params['C_rc_k'] = dict(zip(df["Product"], df["c_rc"]))
        self.params['C_dis_k'] = dict(zip(df["Product"], df["c_dis"]))
        self.params['C_rp_k'] = dict(zip(df["Product"], df["c_rp"]))
        self.params['C_de_k'] = dict(zip(df["Product"], df["c_de"]))

    def _read_rates(self):
        df = pd.read_excel(self.file_path, sheet_name='Rates')
        product_map = {i+1: k for i, k in enumerate(sorted(self.params['K']))}
        df['ProductID'] = df['Product Type (k)'].map(product_map)
        rate_columns = {
            'r_rt_k': 'Return Rate (r_rt)',
            'r_re_k': 'Recycle Rate (r_rc)',
            'r_dis_k': 'Disposal Rate (r_dis)',
            'r_rp_k': 'Repair Rate (r_rp)',
            'r_de_k': 'Decomp. Rate (r_de)'
        }
        for param_name, col_name in rate_columns.items():
            self.params[param_name] = {}
            for _, row in df.iterrows():
                product_id = row['ProductID']
                a, m, b = self._parse_tuple(row[col_name])
                self.params[param_name][product_id] = FuzzyNumber(a, m, b)

    def _read_emissions(self):
        df = pd.read_excel(self.file_path, sheet_name='Emission')
        product_map = {i+1: k for i, k in enumerate(sorted(self.params['K']))}
        df['ProductID'] = df['Product Type (k)'].map(product_map)
        self.params['CO2_p_k'] = df.set_index("ProductID")["Emission per Unit Production (co2_p)"].to_dict()
        self.params['CO2_s_k'] = df.set_index("ProductID")["Emission per Unit Shipping (co2_s)"].to_dict()

    def _read_routing_params(self):
        """
        Optional sheet 'Routing' with either:
        - Rows: Product, q_k
        - And scalar rows: Name, Value (for Q, c_km, F_del, co2_dist)
        Falls back to sensible defaults if not present.
        """
        self.params['q_k'] = {k: 1.0 for k in self.params['K']}
        self.params['Q'] = 999999.0     # big number if not provided
        self.params['c_km'] = 0.0       # cost per km (vehicle)
        self.params['F_del'] = 0.0      # fixed cost per used vehicle
        self.params['co2_dist'] = 0.0   # emission per km (vehicle)

        try:
            df = pd.read_excel(self.file_path, sheet_name='Routing')
            # product footprints
            if 'Product' in df.columns and 'q_k' in df.columns:
                for _, row in df[['Product', 'q_k']].dropna().iterrows():
                    self.params['q_k'][row['Product']] = float(row['q_k'])
            # scalars
            for name in ['Q', 'c_km', 'F_del', 'co2_dist']:
                sub = df[df.get('Name', pd.Series(dtype=str)) == name]
                if not sub.empty:
                    self.params[name] = float(sub.iloc[0]['Value'])
        except Exception:
            # silent fallback to defaults
            pass

    def _set_assumed_parameters(self):
        self.params['gamma1'], self.params['gamma2'] = 1.5, 2.5
        self.params['lambda3'], self.params['lambda4'], self.params['lambda0'] = 0.4, 0.6, 100
        self.params['H'] = [0, 1, 2]
        self.params['P_h'] = {0: 5, 1: 10, 2: 15}
        self.params['alpha_h'] = {h: 1 - np.exp(-0.1 * p) for h, p in self.params['P_h'].items()}
        self.params['beta'] = 0.5

# =============================================================================
# --- SECTION 3: MATHEMATICAL MODEL & FITNESS EVALUATION (for Metaheuristics) ---
# =============================================================================

def _build_greedy_routes_for_depots(assignments, load_dict, Q, Dis_ab):
    """
    Build simple capacity-feasible routes for each depot using nearest-neighbor heuristic.
    assignments: dict {depot: [customers]}
    load_dict: dict {customer: load}
    Q: vehicle capacity
    Dis_ab: distance matrix
    Returns: total_distance_km, vehicle_count
    """
    total_km = 0.0
    total_veh = 0
    for depot, custs in assignments.items():
        # consider only customers with positive load
        pending = [i for i in custs if load_dict.get(i, 0.0) > 1e-9]
        # quick infeasibility check for single-customer over-capacity
        for i in pending:
            if load_dict[i] > Q + 1e-9:
                return float('inf'), float('inf')
        # routes
        while pending:
            total_veh += 1
            route_capacity = Q
            current = depot
            route_km = 0.0
            # greedy fill
            while True:
                feasible = [i for i in pending if load_dict[i] <= route_capacity + 1e-9]
                if not feasible:
                    # return to depot
                    route_km += Dis_ab[(current, depot)]
                    total_km += route_km
                    break
                # pick nearest feasible
                next_c = min(feasible, key=lambda i: Dis_ab[(current, i)])
                route_km += Dis_ab[(current, next_c)]
                route_capacity -= load_dict[next_c]
                current = next_c
                pending.remove(next_c)
            # end route loop
    return total_km, total_veh

def evaluate_fitness(chromosome, params):
    """
    Updated to inject routing costs/emissions for R->I (delivery) and C->I (pickup).
    """
    len_yw, len_yc = len(params['W']), len(params['C'])
    open_w = [params['W'][i] for i, g in enumerate(chromosome[0:len_yw]) if g]
    open_c = [params['C'][i] for i, g in enumerate(chromosome[len_yw:len_yw+len_yc]) if g]
    open_p = [params['P'][i] for i, g in enumerate(chromosome[len_yw+len_yc:-1]) if g]
    chosen_h = chromosome[-1]
    if not all([open_w, open_c, open_p]):
        return (float('inf'), float('inf'), -float('inf')), {}

    X, used_cap = {}, {n: 0 for n in params['M']+params['W']+params['R']+params['C']+params['P']}
    demand_mode = params['demand_mode']

    q_k = params.get('q_k', {k:1.0 for k in params['K']})
    Q = params.get('Q', 999999.0)
    c_km = params.get('c_km', 0.0)
    F_del = params.get('F_del', 0.0)
    co2_dist = params.get('co2_dist', 0.0)
    beta = params.get('beta', 0.5)

    # --- FORWARD FLOW (as before) ---
    # Also build assignments to retailers for routing deliveries
    assign_r_to_i = {}  # i -> r
    for i in params['I']:
        r = min(params['R'], key=lambda rn: params['Dis_ab'][(i, rn)])
        assign_r_to_i[i] = r
        for k in params['K']:
            demand_fuzzy = params['D_ik'].get((i, k))
            if not demand_fuzzy:
                continue
            demand = demand_fuzzy.get_value(demand_mode)
            if demand == 0:
                continue
            w = min(open_w, key=lambda wn: params['Dis_ab'][(r, wn)])
            m = min(params['M'], key=lambda mn: params['Dis_ab'][(w, mn)])
            for path, node in [((m, w, k), m), ((w, r, k), w), ((r, i, k), r)]:
                X[path] = X.get(path, 0) + demand
                used_cap[node] += demand

    # --- REVERSE FLOW (as before) ---
    # Also build assignments to collection centers for routing pickups
    assign_c_to_i = {}  # i -> c
    for i in params['I']:
        c = min(open_c, key=lambda cn: params['Dis_ab'][(i, cn)])
        assign_c_to_i[i] = c
        for k in params['K']:
            base_demand_fuzzy = params['D_ik'].get((i, k))
            if not base_demand_fuzzy:
                continue
            base_demand = base_demand_fuzzy.get_value(demand_mode)
            base_rr = params['r_rt_k'][k].get_value(demand_mode)
            adjusted_rr = max(0.0, min(1.0, base_rr + beta * params['alpha_h'][chosen_h]))
            returned = base_demand * adjusted_rr
            if not returned:
                continue
            X[(i, c, k)] = X.get((i, c, k), 0) + returned
            used_cap[c] += returned

            rate_re = params['r_re_k'][k].get_value(demand_mode)
            rate_dis = params['r_dis_k'][k].get_value(demand_mode)
            total_rate_cd = rate_re + rate_dis
            if total_rate_cd > 0:
                rate_re /= total_rate_cd
                rate_dis /= total_rate_cd

            to_recycle, to_dispose = returned * rate_re, returned * rate_dis
            if to_dispose:
                X[(c, params['N'][0], k)] = X.get((c, params['N'][0], k), 0) + to_dispose
            if to_recycle:
                p = min(open_p, key=lambda pn: params['Dis_ab'][(c, pn)])
                X[(c, p, k)] = X.get((c, p, k), 0) + to_recycle
                used_cap[p] += to_recycle

                rate_rp = params['r_rp_k'][k].get_value(demand_mode)
                rate_de = params['r_de_k'][k].get_value(demand_mode)
                total_rate_pd = rate_rp + rate_de
                if total_rate_pd > 0:
                    rate_rp /= total_rate_pd
                    rate_de /= total_rate_pd

                to_reuse, to_decompose = to_recycle * rate_rp, to_recycle * rate_de
                if to_reuse:
                    w_reuse = min(open_w, key=lambda wn: params['Dis_ab'][(p, wn)])
                    X[(p, w_reuse, k)] = X.get((p, w_reuse, k), 0) + to_reuse
                    used_cap[w_reuse] += to_reuse
                if to_decompose:
                    m_decomp = min(params['M'], key=lambda mn: params['Dis_ab'][(p, mn)])
                    X[(p, m_decomp, k)] = X.get((p, m_decomp, k), 0) + to_decompose
                    used_cap[m_decomp] += to_decompose

    # --- CAPACITY CHECK (unchanged) ---
    if any(used_cap[m] > params['Cap_m'][m] for m in params['M']) or \
       any(used_cap[w] > params['Cap_w'][w] for w in open_w) or \
       any(used_cap[r] > params['Cap_r'][r] for r in params['R']) or \
       any(used_cap[c] > params['Cap_c'][c] for c in open_c) or \
       any(used_cap[p] > params['Cap_p'][p] for p in open_p):
        return (float('inf'), float('inf'), -float('inf')), {}

    # --- COSTS/EMISSIONS (base) ---
    fixed_cost = sum(params['F_w'][w] for w in open_w) + sum(params['F_c'][c] for c in open_c) + sum(params['F_p'][p] for p in open_p)
    ship_cost, handle_cost, buyback_cost, prod_emission, ship_emission, recycle_savings, reuse_savings, satisfaction_from_returns = (0,)*8
    for (a, b, k), val in X.items():
        dist = params['Dis_ab'].get((a, b), 0)
        ship_cost += params['C_ship_k'][k] * dist * val
        ship_emission += params['CO2_s_k'][k] * dist * val
        if a in params['M'] and b in params['W']:
            prod_emission += params['CO2_p_k'][k] * val
        elif a in params['I'] and b in params['C']:
            handle_cost += params['C_rt_k'][k] * val
            buyback_cost += params['P_h'][chosen_h] * val
        elif a in params['C'] and b in params['P']:
            handle_cost += params['C_rc_k'][k] * val
            recycle_savings += params['gamma1'] * val
            satisfaction_from_returns += params['lambda3'] * val
        elif a in params['C'] and b in params['N']:
            handle_cost += params['C_dis_k'][k] * val
        elif a in params['P'] and b in params['W']:
            handle_cost += params['C_rp_k'][k] * val
            reuse_savings += params['gamma2'] * val
            satisfaction_from_returns += params['lambda4'] * val
        elif a in params['P'] and b in params['M']:
            handle_cost += params['C_de_k'][k] * val

    # --- ROUTING LAYER (metaheuristics true tours) ---
    # delivery loads per i
    d_i = {}
    for i in params['I']:
        total = 0.0
        for k in params['K']:
            dem = params['D_ik'].get((i,k))
            if dem:
                total += params['q_k'].get(k,1.0) * dem.get_value(demand_mode)
        d_i[i] = total
    # pickup loads per i (with chosen segment uplift)
    p_i = {}
    for i in params['I']:
        total = 0.0
        for k in params['K']:
            dem = params['D_ik'].get((i,k))
            if dem:
                rr = params['r_rt_k'][k].get_value(demand_mode)
                adj = max(0.0, min(1.0, rr + beta * params['alpha_h'][chosen_h]))
                total += params['q_k'].get(k,1.0) * dem.get_value(demand_mode) * adj
        p_i[i] = total

    # build assignments per depot
    assign_R = {}
    for i, r in assign_r_to_i.items():
        if d_i[i] <= 1e-9:
            continue
        assign_R.setdefault(r, []).append(i)

    assign_C = {}
    for i, c in assign_c_to_i.items():
        if p_i[i] <= 1e-9:
            continue
        assign_C.setdefault(c, []).append(i)

    # compute routes
    del_km, del_veh = _build_greedy_routes_for_depots(assign_R, d_i, Q, params['Dis_ab'])
    pic_km, pic_veh = _build_greedy_routes_for_depots(assign_C, p_i, Q, params['Dis_ab'])
    if math.isinf(del_km) or math.isinf(pic_km):
        return (float('inf'), float('inf'), -float('inf')), {}

    routing_km = del_km + pic_km
    routing_veh = del_veh + pic_veh

    # add routing cost and emission
    Z1 = fixed_cost + ship_cost + handle_cost + buyback_cost + (c_km * routing_km) + (F_del * routing_veh)
    Z2 = prod_emission + ship_emission - recycle_savings - reuse_savings + (co2_dist * routing_km)
    Z3 = satisfaction_from_returns + (params['lambda0'] * params['alpha_h'][chosen_h])

    return (Z1, Z2, Z3), X

# =============================================================================
# --- SECTION 4: ALGORITHM IMPLEMENTATIONS ---
# =============================================================================

# --- 4.1 METAHEURISTIC ALGORITHMS (GA, SA, Hybrid) ---
class GeneticAlgorithm:
    def __init__(self, params, pop_size=300, generations=50, crossover_rate=0.9, mutation_rate=0.05):
        self.params, self.pop_size, self.generations = params, pop_size, generations
        self.crossover_rate, self.mutation_rate = crossover_rate, mutation_rate
        self.len_yw, self.len_yc, self.len_yp = len(params['W']), len(params['C']), len(params['P'])
        self.chromosome_length = self.len_yw + self.len_yc + self.len_yp

    def generate_individual(self):
        chromosome = [random.randint(0, 1) for _ in range(self.chromosome_length)]
        if not any(chromosome[0:self.len_yw]):
            chromosome[random.randint(0, self.len_yw - 1)] = 1
        if not any(chromosome[self.len_yw:self.len_yw + self.len_yc]):
            chromosome[random.randint(self.len_yw, self.len_yw + self.len_yc - 1)] = 1
        if not any(chromosome[self.len_yw + self.len_yc:]):
            chromosome[random.randint(self.len_yw + self.len_yc, self.chromosome_length - 1)] = 1
        chromosome.append(random.choice(self.params['H']))
        return chromosome

    def non_dominated_sort(self, population_with_fitness):
        pop_indices, fronts = list(range(len(population_with_fitness))), []
        while pop_indices:
            current_front_indices, temp_pop_indices = [], list(pop_indices)
            for p_idx in temp_pop_indices:
                is_dominated = False
                for q_idx in temp_pop_indices:
                    if p_idx == q_idx:
                        continue
                    p_fit, q_fit = population_with_fitness[p_idx][1], population_with_fitness[q_idx][1]
                    if (q_fit[0] <= p_fit[0] and q_fit[1] <= p_fit[1] and q_fit[2] >= p_fit[2]) and \
                       (q_fit[0] < p_fit[0] or q_fit[1] < p_fit[1] or q_fit[2] > p_fit[2]):
                        is_dominated = True
                        break
                if not is_dominated:
                    current_front_indices.append(p_idx)
            fronts.append(current_front_indices)
            for idx in current_front_indices:
                pop_indices.remove(idx)
        return fronts

    def crowding_distance(self, front, population_with_fitness):
        distances = {idx: 0 for idx in front}
        if len(front) <= 2:
            return {idx: float('inf') for idx in front}
        for m in range(3):
            sorted_front = sorted(front, key=lambda idx: population_with_fitness[idx][1][m], reverse=(m == 2))
            distances[sorted_front[0]] = distances[sorted_front[-1]] = float('inf')
            obj_min, obj_max = population_with_fitness[sorted_front[0]][1][m], population_with_fitness[sorted_front[-1]][1][m]
            if obj_max == obj_min:
                continue
            for i in range(1, len(sorted_front) - 1):
                prev_obj, next_obj = population_with_fitness[sorted_front[i-1]][1][m], population_with_fitness[sorted_front[i+1]][1][m]
                distances[sorted_front[i]] += (next_obj - prev_obj) / (obj_max - obj_min)
        return distances

    def selection(self, population_with_fitness, fronts):
        parents, rank_map = [], {}
        for rank, front in enumerate(fronts):
            distances = self.crowding_distance(front, population_with_fitness)
            for idx in front:
                rank_map[idx] = (rank, distances[idx])
        for _ in range(self.pop_size):
            p1_idx, p2_idx = random.sample(list(range(len(population_with_fitness))), 2)
            p1_rank, p1_dist = rank_map[p1_idx]
            p2_rank, p2_dist = rank_map[p2_idx]
            if p1_rank < p2_rank:
                parents.append(population_with_fitness[p1_idx][0])
            elif p2_rank < p1_rank:
                parents.append(population_with_fitness[p2_idx][0])
            elif p1_dist > p2_dist:
                parents.append(population_with_fitness[p1_idx][0])
            else:
                parents.append(population_with_fitness[p2_idx][0])
        return parents

    def crossover(self, p1, p2):
        c1, c2 = list(p1), list(p2)
        if random.random() < self.crossover_rate:
            for i in range(self.chromosome_length):
                if random.random() < 0.5:
                    c1[i], c2[i] = c2[i], c1[i]
            if random.random() < 0.5:
                c1[-1], c2[-1] = c2[-1], c1[-1]
        return c1, c2

    def mutate(self, chromosome):
        mutated = list(chromosome)
        for i in range(self.chromosome_length):
            if random.random() < self.mutation_rate:
                mutated[i] = 1 - mutated[i]
        if random.random() < self.mutation_rate:
            mutated[-1] = random.choice(self.params['H'])
        return mutated

    def run(self):
        print("3. Starting Genetic Algorithm (NSGA-II)...")
        population = [self.generate_individual() for _ in range(self.pop_size)]
        for gen in range(self.generations):
            pop_with_fitness = [(chrom, *evaluate_fitness(chrom, self.params)) for chrom in population]
            fronts = self.non_dominated_sort(pop_with_fitness)
            parents = self.selection(pop_with_fitness, fronts)
            offspring = [self.mutate(c) for p1, p2 in zip(parents[::2], parents[1::2]) for c in self.crossover(p1, p2)]
            combined_population = population + offspring
            combined_with_fitness = [(chrom, *evaluate_fitness(chrom, self.params)) for chrom in combined_population]
            new_fronts = self.non_dominated_sort(combined_with_fitness)
            new_population = []
            for front_indices in new_fronts:
                if len(new_population) + len(front_indices) <= self.pop_size:
                    new_population.extend([combined_with_fitness[i][0] for i in front_indices])
                else:
                    distances = self.crowding_distance(front_indices, combined_with_fitness)
                    sorted_front = sorted(front_indices, key=lambda idx: distances[idx], reverse=True)
                    remaining_spots = self.pop_size - len(new_population)
                    new_population.extend([combined_with_fitness[i][0] for i in sorted_front[:remaining_spots]])
                    break
            population = new_population
            if (gen + 1) % 20 == 0:
                print(f"   GA Generation {gen + 1}/{self.generations} complete.")
        final_pop_with_fitness = [(chrom, *evaluate_fitness(chrom, self.params)) for chrom in population]
        final_fronts = self.non_dominated_sort(final_pop_with_fitness)
        pareto_solutions = [final_pop_with_fitness[i] for i in final_fronts[0]]
        print("...GA phase finished.\n")
        return pareto_solutions

class HybridGASA:
    def __init__(self, params, pop_size=300, generations=50):
        self.params = params
        self.ga = GeneticAlgorithm(params, pop_size=pop_size, generations=generations)
        self.sa = SimulatedAnnealing(params)

    def run(self):
        ga_solutions = self.ga.run()
        if not ga_solutions:
            print("GA did not find any solutions. Halting.")
            return []
        print(f"4. Starting Simulated Annealing refinement on {len(ga_solutions)} GA solutions...")
        costs = [s[1][0] for s in ga_solutions if s[1][0] != float('inf')]
        emissions = [s[1][1] for s in ga_solutions if s[1][1] != float('inf')]
        satisfactions = [s[1][2] for s in ga_solutions if s[1][2] != -float('inf')]
        if not all([costs, emissions, satisfactions]):
            print("...SA refinement skipped: No valid GA solutions to refine.")
            return ga_solutions
        objective_ranges = {'z1_min': min(costs), 'z1_max': max(costs), 'z2_min': min(emissions), 'z2_max': max(emissions), 'z3_min': min(satisfactions), 'z3_max': max(satisfactions)}
        refined_solutions = []
        for i, (chrom, _, _) in enumerate(ga_solutions):
            print(f"   Refining GA solution {i+1}/{len(ga_solutions)}...")
            refined_chrom = self.sa.run(chrom, objective_ranges)
            refined_fitness, refined_flows = evaluate_fitness(refined_chrom, self.params)
            refined_solutions.append((refined_chrom, refined_fitness, refined_flows))
        print("...SA refinement finished.\n")
        combined_solutions = ga_solutions + refined_solutions
        final_front_indices = self.ga.non_dominated_sort(combined_solutions)[0]
        return [combined_solutions[i] for i in final_front_indices]

class SimulatedAnnealing:
    def __init__(self, params, t_initial=1000, t_final=1, alpha=0.95, max_tries=50):
        self.params, self.t_initial, self.t_final, self.alpha, self.max_tries = params, t_initial, t_final, alpha, max_tries

    def randomize_solution(self, chromosome):
        mutated = list(chromosome)
        idx = random.randint(0, len(mutated) - 2)
        mutated[idx] = 1 - mutated[idx]
        if random.random() < 0.2:
            mutated[-1] = random.choice(self.params['H'])
        return mutated

    def run(self, initial_solution, objective_ranges):
        current_solution, best_solution = initial_solution, initial_solution
        current_fitness, _ = evaluate_fitness(current_solution, self.params)
        t = self.t_initial
        z1_range = objective_ranges['z1_max'] - objective_ranges['z1_min']
        z2_range = objective_ranges['z2_max'] - objective_ranges['z2_min']
        z3_range = objective_ranges['z3_max'] - objective_ranges['z3_min']

        def calculate_energy(fitness):
            if any(r <= 0 for r in [z1_range, z2_range, z3_range]):
                return float('inf')
            norm_z1 = (fitness[0] - objective_ranges['z1_min']) / z1_range
            norm_z2 = (fitness[1] - objective_ranges['z2_min']) / z2_range
            norm_z3 = (objective_ranges['z3_max'] - fitness[2]) / z3_range
            return norm_z1 + norm_z2 + norm_z3

        current_energy = best_energy = calculate_energy(current_fitness)
        while t > self.t_final:
            for _ in range(self.max_tries):
                new_solution = self.randomize_solution(current_solution)
                new_fitness, _ = evaluate_fitness(new_solution, self.params)
                if new_fitness[0] == float('inf'):
                    continue
                new_energy = calculate_energy(new_fitness)
                delta_energy = new_energy - current_energy
                if delta_energy < 0:
                    current_solution, current_energy = new_solution, new_energy
                    if current_energy < best_energy:
                        best_solution, best_energy = new_solution, new_energy
                elif random.random() < math.exp(-delta_energy / t):
                    current_solution, current_energy = new_solution, new_energy
            t *= self.alpha
        return best_solution

# --- 4.2 EXACT ALGORITHM (e-Constraint) ---
def find_objective_ranges(params, base_prob, Z1, Z2, Z3):
    print("   Determining realistic objective ranges...")
    ranges = {}
    for name, expr, sense in [("Z2_min", Z2, LpMinimize), ("Z3_max", Z3, LpMaximize)]:
        prob_range = base_prob.copy()
        prob_range.setObjective(expr)
        prob_range.sense = sense
        prob_range.solve()
        if prob_range.status == 1:
            ranges[name] = (value(Z2), value(Z3))
            print(f"     -> Found optimal point for {name}: Z2={value(Z2):.2f}, Z3={value(Z3):.2f}")
        else:
            return None
    if "Z2_min" not in ranges or "Z3_max" not in ranges:
        return None
    z2_min, z3_max = ranges["Z2_min"][0], ranges["Z3_max"][1]
    z2_max, z3_min = ranges["Z3_max"][0], ranges["Z2_min"][1]
    return min(z2_min, z2_max), max(z2_min, z2_max), min(z3_min, z3_max), max(z3_min, z3_max)

def solve_with_e_constraint(params, num_steps=5):
    if not PULP_AVAILABLE:
        print("\nERROR: 'pulp' library not installed. Cannot run e-Constraint method.")
        print("Please install it using: pip install pulp")
        return None
    print(f"3. Starting e-Constraint Method with {num_steps} steps for each objective.")

    demand_mode = params['demand_mode']
    # decision vars (facility & buyback)
    Yw = LpVariable.dicts("Yw", params['W'], cat='Binary')
    Yc = LpVariable.dicts("Yc", params['C'], cat='Binary')
    Yp = LpVariable.dicts("Yp", params['P'], cat='Binary')
    Th = LpVariable.dicts("Th", params['H'], cat='Binary')

    # flow arcs
    flow_paths = [(a_node, b_node, k)
                  for a_type, b_type, k_type in [('M','W','K'), ('W','R','K'), ('W','I','K'), ('R','I','K'),
                                                 ('I','C','K'), ('C','P','K'), ('C','N','K'), ('P','W','K'), ('P','M','K')]
                  for a_node in params[a_type]
                  for b_node in params[b_type]
                  for k in params[k_type]]
    X = LpVariable.dicts("X", flow_paths, lowBound=0)

    # buyback split (as before)
    buyback_flow = LpVariable.dicts("buyback_flow",
                                    [(h, i, c, k) for h in params['H'] for i in params['I'] for c in params['C'] for k in params['K']],
                                    lowBound=0)
    Ret = LpVariable.dicts("Ret", [(h, i, k) for h in params['H'] for i in params['I'] for k in params['K']], lowBound=0)

    # NEW: assignment binaries (retailer and collection center)
    Zr = LpVariable.dicts("Zr", [(r, i) for r in params['R'] for i in params['I']], cat='Binary')
    Zc = LpVariable.dicts("Zc", [(c, i) for c in params['C'] for i in params['I']], cat='Binary')

    # big-M per product
    M_k = {k: sum(params['D_ik'][(i, k)].b for i in params['I'] if (i, k) in params['D_ik']) for k in params['K']}

    # consolidated demand per (i,k) and total per i for linking
    D_ik_mean = {(i,k): params['D_ik'][(i,k)].get_value(demand_mode) if (i,k) in params['D_ik'] else 0.0
                 for i in params['I'] for k in params['K']}
    D_i_total = {i: sum(D_ik_mean[(i,k)] for k in params['K']) for i in params['I']}

    # OBJECTIVES
    fixed_cost = lpSum(params['F_w'][w] * Yw[w] for w in params['W']) + \
                 lpSum(params['F_c'][c] * Yc[c] for c in params['C']) + \
                 lpSum(params['F_p'][p] * Yp[p] for p in params['P'])
    shipping_cost = lpSum(params['C_ship_k'][k] * params['Dis_ab'][(a,b)] * X[(a,b,k)] for a,b,k in X)
    handling_cost = lpSum(params['C_rt_k'][k] * X[(i,c,k)] for i in params['I'] for c in params['C'] for k in params['K']) + \
                    lpSum(params['C_rc_k'][k] * X[(c,p,k)] for c in params['C'] for p in params['P'] for k in params['K']) + \
                    lpSum(params['C_dis_k'][k] * X[(c,n,k)] for c in params['C'] for n in params['N'] for k in params['K']) + \
                    lpSum(params['C_rp_k'][k] * X[(p,w,k)] for p in params['P'] for w in params['W'] for k in params['K']) + \
                    lpSum(params['C_de_k'][k] * X[(p,m,k)] for p in params['P'] for m in params['M'] for k in params['K'])
    buyback_cost_expr = lpSum(params['P_h'][h] * buyback_flow[(h,i,c,k)] for h,i,c,k in buyback_flow)

    # NEW: linear star routing distance (retailer delivery + collection pickup)
    c_km = params.get('c_km', 0.0)
    co2_dist = params.get('co2_dist', 0.0)
    routing_star_dist = lpSum(2 * params['Dis_ab'][(r, i)] * Zr[(r, i)] for r in params['R'] for i in params['I']) + \
                        lpSum(2 * params['Dis_ab'][(c, i)] * Zc[(c, i)] for c in params['C'] for i in params['I'])

    Z1 = fixed_cost + shipping_cost + handling_cost + buyback_cost_expr + c_km * routing_star_dist

    prod_emission = lpSum(params['CO2_p_k'][k] * X[(m,w,k)] for m in params['M'] for w in params['W'] for k in params['K'])
    ship_emission = lpSum(params['CO2_s_k'][k] * params['Dis_ab'][(a,b)] * X[(a,b,k)] for a,b,k in X)
    Z2 = prod_emission + ship_emission \
         - (params['gamma1'] * lpSum(X[(c,p,k)] for c in params['C'] for p in params['P'] for k in params['K'])) \
         - (params['gamma2'] * lpSum(X[(p,w,k)] for p in params['P'] for w in params['W'] for k in params['K'])) \
         + co2_dist * routing_star_dist

    Z3 = (params['lambda3'] * lpSum(X[(c,p,k)] for c in params['C'] for p in params['P'] for k in params['K'])) + \
         (params['lambda4'] * lpSum(X[(p,w,k)] for p in params['P'] for w in params['W'] for k in params['K'])) + \
         lpSum(params['lambda0'] * params['alpha_h'][h] * Th[h] for h in params['H'])

    prob = LpProblem("BaseModel", LpMinimize)

    # buyback split (unchanged)
    for i in params['I']:
        for c in params['C']:
            for k in params['K']:
                prob += X[(i,c,k)] == lpSum(buyback_flow[(h,i,c,k)] for h in params['H'])
                demand_fuzzy = params['D_ik'].get((i,k))
                M_ik = demand_fuzzy.b if demand_fuzzy else 0
                for h in params['H']:
                    prob += buyback_flow[(h,i,c,k)] <= M_ik * Th[h]
        for k in params['K']:
            for h in params['H']:
                prob += Ret[(h,i,k)] == lpSum(buyback_flow[(h,i,c,k)] for c in params['C'])
            prob += lpSum(Ret[(h,i,k)] for h in params['H']) == lpSum(X[(i,c,k)] for c in params['C'])

    # DEMAND: retailer-only exact fulfillment (no split across retailers due to Zr == 1)
    for i in params['I']:
        for k in params['K']:
            prob += lpSum(X[(r,i,k)] for r in params['R']) == D_ik_mean[(i,k)]
    # forbid W->I direct shipments (enforce retailer-only deliveries)
    for w in params['W']:
        for i in params['I']:
            for k in params['K']:
                prob += X[(w,i,k)] == 0

    # capacities (unchanged)
    for w in params['W']:
        prob += lpSum(X[(m,w,k)] for m in params['M'] for k in params['K']) + lpSum(X[(p,w,k)] for p in params['P'] for k in params['K']) <= params['Cap_w'][w] * Yw[w]
    for c in params['C']:
        prob += lpSum(X[(i,c,k)] for i in params['I'] for k in params['K']) <= params['Cap_c'][c] * Yc[c]
        prob += lpSum(X[(c,p,k)] for p in params['P'] for k in params['K']) + lpSum(X[(c,n,k)] for n in params['N'] for k in params['K']) <= params['Cap_c'][c] * Yc[c]
    for p in params['P']:
        prob += lpSum(X[(c,p,k)] for c in params['C'] for k in params['K']) <= params['Cap_p'][p] * Yp[p]
        prob += lpSum(X[(p,w,k)] for w in params['W'] for k in params['K']) + lpSum(X[(p,m,k)] for m in params['M'] for k in params['K']) <= params['Cap_p'][p] * Yp[p]
    for r in params['R']:
        prob += lpSum(X[(w,r,k)] for w in params['W'] for k in params['K']) <= params['Cap_r'][r]
    for m in params['M']:
        prob += lpSum(X[(m,w,k)] for w in params['W'] for k in params['K']) <= params['Cap_m'][m]

    # flow balances (unchanged logic)
    for w in params['W']:
        for k in params['K']:
            prob += lpSum(X[(m,w,k)] for m in params['M']) + lpSum(X[(p,w,k)] for p in params['P']) == lpSum(X[(w,r,k)] for r in params['R']) + lpSum(X[(w,i,k)] for i in params['I'])
    for r in params['R']:
        for k in params['K']:
            prob += lpSum(X[(w,r,k)] for w in params['W']) == lpSum(X[(r,i,k)] for i in params['I'])

    # returns linkage (unchanged equations with Th)
    for i in params['I']:
        for k in params['K']:
            T_ik = lpSum(X[(r,i,k)] for r in params['R']) + lpSum(X[(w,i,k)] for w in params['W'])
            rho_k = params['r_rt_k'][k].get_value(demand_mode)
            beta = params.get('beta', 0.5)
            M_ik = sum(params['D_ik'][(ii, k)].b for ii in params['I'] if (ii, k) in params['D_ik'])
            for h in params['H']:
                adj = rho_k + beta * params['alpha_h'][h]
                prob += Ret[(h,i,k)] <= adj * T_ik + M_ik * (1 - Th[h])
                prob += Ret[(h,i,k)] >= adj * T_ik - M_ik * (1 - Th[h])

    # Arc gating with open/close decisions (Big-M per product)
    for k in params['K']:
        Mk = M_k[k]
        for w in params['W']:
            for m in params['M']:
                prob += X[(m,w,k)] <= Mk * Yw[w]
            for p in params['P']:
                prob += X[(p,w,k)] <= Mk * Yw[w]
            for i in params['I']:
                prob += X[(w,i,k)] <= Mk * Yw[w]   # equals 0 already above
        for c in params['C']:
            for i in params['I']:
                prob += X[(i,c,k)] <= Mk * Yc[c]
            for p in params['P']:
                prob += X[(c,p,k)] <= Mk * Yp[p]
            for n in params['N']:
                prob += X[(c,n,k)] <= Mk
        for p in params['P']:
            for m in params['M']:
                prob += X[(p,m,k)] <= Mk * Yp[p]

    # normalization splits at C and P (unchanged)
    for c in params['C']:
        for k in params['K']:
            total_in = lpSum(X[(i,c,k)] for i in params['I'])
            rate_re = params['r_re_k'][k].get_value(demand_mode)
            rate_dis = params['r_dis_k'][k].get_value(demand_mode)
            total_rate_cd = rate_re + rate_dis
            if total_rate_cd > 0:
                prob += lpSum(X[(c,p,k)] for p in params['P']) == total_in * (rate_re / total_rate_cd)
                prob += lpSum(X[(c,n,k)] for n in params['N']) == total_in * (rate_dis / total_rate_cd)

    for p in params['P']:
        for k in params['K']:
            total_in = lpSum(X[(c,p,k)] for c in params['C'])
            rate_rp = params['r_rp_k'][k].get_value(demand_mode)
            rate_de = params['r_de_k'][k].get_value(demand_mode)
            total_rate_pd = rate_rp + rate_de
            if total_rate_pd > 0:
                prob += lpSum(X[(p,w,k)] for w in params['W']) == total_in * (rate_rp / total_rate_pd)
                prob += lpSum(X[(p,m,k)] for m in params['M']) == total_in * (rate_de / total_rate_pd)

    # Exactly one buy-back price segment
    prob += lpSum(Th[h] for h in params['H']) == 1

    # NEW: unique service constraints
    for i in params['I']:
        prob += lpSum(Zr[(r,i)] for r in params['R']) == 1
        prob += lpSum(Zc[(c,i)] for c in params['C']) == 1
        # link deliveries to chosen retailer
        prob += lpSum(lpSum(X[(r,i,k)] for k in params['K']) for r in params['R']) == D_i_total[i]
        for r in params['R']:
            prob += lpSum(X[(r,i,k)] for k in params['K']) <= D_i_total[i] * Zr[(r,i)]
        # link returns to chosen collection center (no split)
        M_i = sum(params['D_ik'][(i,k)].b for k in params['K'] if (i,k) in params['D_ik'])
        for c in params['C']:
            prob += lpSum(X[(i,c,k)] for k in params['K']) <= M_i * Zc[(c,i)]

    # determine epsilon ranges
    ranges = find_objective_ranges(params, prob, Z1, Z2, Z3)
    if ranges is None:
        print("Could not determine epsilon ranges, using estimates.")
        z2_min, z2_max, z3_min, z3_max = 5000, 25000, 100, 1000
    else:
        z2_min, z2_max, z3_min, z3_max = ranges
    print(f"Realistic range for Z2 (Emissions): [{z2_min:.2f}, {z2_max:.2f}]")
    print(f"Realistic range for Z3 (Satisfaction): [{z3_min:.2f}, {z3_max:.2f}]")

    pareto_front = []
    for e2 in np.linspace(z2_min, z2_max, num_steps):
        for e3 in np.linspace(z3_min, z3_max, num_steps):
            print(f"\nSolving for Epsilon_2 <= {e2:.2f} and Epsilon_3 >= {e3:.2f}...")
            prob_e = prob.copy()
            prob_e.setObjective(Z1)
            prob_e += Z2 <= e2, "Epsilon_Constraint_Z2"
            prob_e += Z3 >= e3, "Epsilon_Constraint_Z3"
            prob_e.solve()
            if prob_e.status == 1:
                z1_val, z2_val, z3_val = value(Z1), value(Z2), value(Z3)
                # compute realized star distance from Zr/Zc values for reporting
                star_km = 0.0
                for r in params['R']:
                    for i in params['I']:
                        zv = value(Zr[(r,i)])
                        if zv is not None and zv > 0.5:
                            star_km += 2 * params['Dis_ab'][(r,i)]
                for c in params['C']:
                    for i in params['I']:
                        zv = value(Zc[(c,i)])
                        if zv is not None and zv > 0.5:
                            star_km += 2 * params['Dis_ab'][(c,i)]
                solution = {
                    'objectives': (z1_val, z2_val, z3_val),
                    'Yw': {w: Yw[w].varValue for w in params['W']},
                    'Yc': {c: Yc[c].varValue for c in params['C']},
                    'Yp': {p: Yp[p].varValue for p in params['P']},
                    'Th': {h: Th[h].varValue for h in params['H']},
                    'Zr': {(r,i): value(Zr[(r,i)]) for r in params['R'] for i in params['I']},
                    'Zc': {(c,i): value(Zc[(c,i)]) for c in params['C'] for i in params['I']},
                    'routing_star_km': star_km,
                    'X': {key: var.varValue for key, var in X.items() if var.varValue and var.varValue > 0.01}
                }
                pareto_front.append(solution)
                print(f"  -> Feasible solution found: Z1={z1_val:.2f}, Z2={z2_val:.2f}, Z3={z3_val:.2f}")
            else:
                print("  -> No feasible solution found for these epsilon values.")

    # Pareto filter
    final_pareto = []
    for p1 in pareto_front:
        is_dominated = False
        for p2 in pareto_front:
            if p1 is p2:
                continue
            p2_obj, p1_obj = p2['objectives'], p1['objectives']
            if (p2_obj[0] <= p1_obj[0] and p2_obj[1] <= p1_obj[1] and p2_obj[2] >= p1_obj[2]) and \
               (p2_obj[0] < p1_obj[0] or p2_obj[1] < p1_obj[1] or p2_obj[2] > p1_obj[2]):
                is_dominated = True
                break
        if not is_dominated:
            final_pareto.append(p1)
    return final_pareto

# =============================================================================
# --- SECTION 5: RESULTS VISUALIZATION ---
# =============================================================================
def _estimate_metaheuristic_routing_stats(params, demand_mode, chosen_h, open_c):
    """Recompute greedy routing stats for display (same logic as evaluate_fitness)."""
    q_k = params.get('q_k', {k:1.0 for k in params['K']})
    Q = params.get('Q', 999999.0)

    # deliveries: assign to nearest retailer
    d_i = {}
    for i in params['I']:
        total = 0.0
        for k in params['K']:
            dem = params['D_ik'].get((i,k))
            if dem:
                total += q_k.get(k,1.0) * dem.get_value(demand_mode)
        d_i[i] = total
    assign_R = {}
    for i in params['I']:
        if d_i[i] <= 1e-9:
            continue
        r = min(params['R'], key=lambda rn: params['Dis_ab'][(i,rn)])
        assign_R.setdefault(r, []).append(i)

    # pickups: assign to nearest OPEN collection center
    beta = params.get('beta', 0.5)
    p_i = {}
    for i in params['I']:
        total = 0.0
        for k in params['K']:
            dem = params['D_ik'].get((i,k))
            if dem:
                rr = params['r_rt_k'][k].get_value(demand_mode)
                adj = max(0.0, min(1.0, rr + beta * params['alpha_h'][chosen_h]))
                total += q_k.get(k,1.0) * dem.get_value(demand_mode) * adj
        p_i[i] = total
    assign_C = {}
    if open_c:
        for i in params['I']:
            if p_i[i] <= 1e-9:
                continue
            c = min(open_c, key=lambda cn: params['Dis_ab'][(i,cn)])
            assign_C.setdefault(c, []).append(i)
    else:
        assign_C = {}

    del_km, del_veh = _build_greedy_routes_for_depots(assign_R, d_i, Q, params['Dis_ab'])
    pic_km, pic_veh = _build_greedy_routes_for_depots(assign_C, p_i, Q, params['Dis_ab'])
    if math.isinf(del_km) or math.isinf(pic_km):
        return {'delivery_km': float('inf'), 'pickup_km': float('inf'), 'vehicles': float('inf')}
    return {'delivery_km': del_km, 'pickup_km': pic_km, 'vehicles': del_veh + pic_veh}

def display_results(solutions, params, method_name):
    print("\n" + "="*80 + f"\n5. FINAL RESULTS: PARETO FRONT ANALYSIS ({method_name})\n" + "="*80)
    if not solutions:
        print("\nNo non-dominated solutions were found.")
        return

    if method_name in ["Genetic Algorithm", "Hybrid GA-SA", "MOPSO"]:
        valid_solutions = [s for s in solutions if s[1][0] != float('inf')]
    elif method_name == "e-Constraint Method":
        valid_solutions = solutions
    else:
        valid_solutions = []

    if not valid_solutions:
        print("\nNo feasible solutions were found by the algorithm.")
        return

    print(f"\nFound {len(valid_solutions)} non-dominated, feasible solutions on the Pareto front.")

    if method_name in ["Genetic Algorithm", "Hybrid GA-SA", "MOPSO"]:
        costs = [sol[1][0] for sol in valid_solutions]
        emissions = [sol[1][1] for sol in valid_solutions]
        satisfactions = [sol[1][2] for sol in valid_solutions]
        sorted_solutions = sorted(valid_solutions, key=lambda x: x[1][0])
    elif method_name == "e-Constraint Method":
        costs = [sol['objectives'][0] for sol in valid_solutions]
        emissions = [sol['objectives'][1] for sol in valid_solutions]
        satisfactions = [sol['objectives'][2] for sol in valid_solutions]
        sorted_solutions = sorted(valid_solutions, key=lambda x: x['objectives'][0])

    top_solutions = sorted_solutions[:10]
    if len(sorted_solutions) > 10:
        print(f"Displaying top 10 solutions (out of {len(sorted_solutions)} total solutions, sorted by cost).")

    for i, sol in enumerate(top_solutions):
        print("\n" + "-"*80 + f"\nSOLUTION #{i+1} (Sorted by Cost)\n" + "-"*80)

        if method_name in ["Genetic Algorithm", "Hybrid GA-SA", "MOPSO"]:
            chrom, fitness, flows = sol
            len_yw, len_yc = len(params['W']), len(params['C'])
            open_w = sorted([params['W'][j] for j, g in enumerate(chrom[0:len_yw]) if g])
            open_c = sorted([params['C'][j] for j, g in enumerate(chrom[len_yw:len_yw+len_yc]) if g])
            open_p = sorted([params['P'][j] for j, g in enumerate(chrom[len_yw+len_yc:-1]) if g])
            chosen_h = chrom[-1]
        else:  # e-Constraint Method
            fitness, flows = sol['objectives'], sol['X']
            open_w = sorted([w for w, val in sol['Yw'].items() if val > 0.5])
            open_c = sorted([c for c, val in sol['Yc'].items() if val > 0.5])
            open_p = sorted([p for p, val in sol['Yp'].items() if val > 0.5])
            chosen_h = [h for h, val in sol['Th'].items() if val > 0.5][0]

        print(">> OBJECTIVE VALUES:")
        print(f"  - Z1 (Total Cost):             {fitness[0]:>15,.2f}")
        print(f"  - Z2 (Carbon Emissions):       {fitness[1]:>15,.2f}")
        print(f"  - Z3 (Customer Satisfaction):  {fitness[2]:>15,.2f}")

        # Routing stats
        if method_name in ["Genetic Algorithm", "Hybrid GA-SA"]:
            stats = _estimate_metaheuristic_routing_stats(params, params['demand_mode'], chosen_h, open_c)
            if math.isfinite(stats['delivery_km']):
                print("\n>> ROUTING SUMMARY (Greedy true tours):")
                print(f"  - Delivery distance (R→I):     {stats['delivery_km']:>15,.2f} km")
                print(f"  - Pickup distance (C→I):       {stats['pickup_km']:>15,.2f} km")
                print(f"  - Vehicles used (total):       {stats['vehicles']:>15d}")
        elif method_name == "e-Constraint Method":
            star = sol.get('routing_star_km', None)
            if star is not None:
                print("\n>> ROUTING SUMMARY (MILP star approximation):")
                print(f"  - Approx route distance:       {star:>15,.2f} km")
                print("  - (VRP tours not embedded; metaheuristics compute real tours.)")

        print("\n>> CHOSEN FACILITY LOCATIONS:")
        if open_w:
            print("  - Warehouses to Open:")
            for w_id in open_w:
                lat, lon = params['all_locations'][w_id]
                print(f"    - {w_id:<4} at location (Lat: {lat:.4f}, Lon: {lon:.4f})")
        if open_c:
            print("  - Collection Centers to Open:")
            for c_id in open_c:
                lat, lon = params['all_locations'][c_id]
                print(f"    - {c_id:<4} at location (Lat: {lat:.4f}, Lon: {lon:.4f})")
        if open_p:
            print("  - Repair Centers to Open:")
            for p_id in open_p:
                lat, lon = params['all_locations'][p_id]
                print(f"    - {p_id:<4} at location (Lat: {lat:.4f}, Lon: {lon:.4f})")

        print(f"\n>> CHOSEN PRICING STRATEGY:")
        print(f"  - Buy-back Price Segment (Th):  Segment {chosen_h} (Price: {params['P_h'][chosen_h]})")

        print("\n>> MATERIAL FLOWS (X > 0):")
        if not flows:
            print("  - No significant flows in this solution.")
        else:
            for path, value in sorted(flows.items()):
                print(f"  - Flow from {path[0]:<4} to {path[1]:<4} of {path[2]:<3}: {value:>10.2f} units")

    print("\n" + "="*80 + "\nEnd of Detailed Results.\n" + "="*80 + "\n")

    fig = plt.figure(figsize=(12, 9))
    ax = fig.add_subplot(111, projection='3d')
    sc = ax.scatter(costs, emissions, satisfactions, c=satisfactions, cmap='viridis', marker='o', s=70, alpha=0.8, edgecolors='k')
    ax.set_title(f'3D Pareto Front from {method_name} (Mode: {params["demand_mode"]})', fontsize=18, pad=20)
    ax.set_xlabel('Z1: Total Cost (Minimize)', fontsize=12, labelpad=10)
    ax.set_ylabel('Z2: Carbon Emissions (Minimize)', fontsize=12, labelpad=10)
    ax.set_zlabel('Z3: Customer Satisfaction (Maximize)', fontsize=12, labelpad=10)
    fig.colorbar(sc, label='Z3: Customer Satisfaction Level')
    ax.view_init(elev=20., azim=-65)
    plt.tight_layout()
    plt.show()

# =============================================================================
# --- PSO HEURISTIC (Integrated) ---
# =============================================================================
class _KeyAdapter:
    """
    Helper to provide array-like indexing order_keys[cust_list] for split routing.
    Wraps a dict {cust_id: key} and returns a numpy array when indexed by a list of ids.
    """
    def __init__(self, mapping):
        self.m = mapping
    def __getitem__(self, ids):
        return np.array([self.m[i] for i in ids], dtype=float)

class PSO:
    """
    PSO heuristic for Closed-Loop Supply Chain with Route Planning (forward + reverse).

    Decisions (all in [0,1]):
        [ y_w | y_c | y_p | src_key[i] | ord_fwd[i] | ord_rev[i] ]
    Decoding:
        - Open facilities (threshold 0.5).
        - For each customer i:
            * choose source type (W vs R) via src_key
            * assign to nearest OPEN facility of that type (fallbacks handled)
        - Build forward VRP routes per open W/R with greedy split by Q using ord_fwd keys
        - Build reverse VRP pickup routes per open C using ord_rev keys

    Cost:
        vehicle_km_cost + fixed_setup_costs + penalties (facility capacity overflow, no-open category).
    """
    def __init__(self, params,
                 n_particles=80, iters=400, seed=7,
                 c1=2.05, c2=2.05, constriction=True,
                 vmax=0.25,
                 penalty_no_open=1e6,
                 penalty_capacity=1000):
        self.p = params
        self.rng = np.random.default_rng(seed)
        self.n_particles = n_particles
        self.iters = iters
        self.c1, self.c2 = c1, c2
        self.vmax = vmax
        self.penalty_no_open = penalty_no_open
        self.penalty_capacity = penalty_capacity

        # constriction setup
        if constriction:
            phi = c1 + c2
            if phi <= 4:
                raise ValueError("For constriction PSO, require c1+c2 > 4.")
            self.chi = 2.0 / abs(2 - phi - np.sqrt(phi**2 - 4*phi))
            self.w = 1.0
        else:
            self.chi = 1.0
            self.w = 0.9

        # unpack sets
        self.W = list(self.p.get('W', []))
        self.C = list(self.p.get('C', []))
        self.P = list(self.p.get('P', []))
        self.H = list(self.p.get('H', []))

        # dim of decision vector: align with GA chromosome (y_w | y_c | y_p | chosen_h)
        self.nW, self.nC, self.nP = len(self.W), len(self.C), len(self.P)
        self.dim = self.nW + self.nC + self.nP + 1

        # quick handles
        self.Dis = self.p['Dis_ab']
        self.all_locs = self.p['all_locations']

    def _defuzz(self, fn_like):
        if hasattr(fn_like, "get_value"):
            return float(fn_like.get_value(self.p.get('demand_mode', 'mean')))
        return float(fn_like)

    def _prepare_loads(self):
        K = self.p['K']
        q_k = self.p.get('q_k', {k:1.0 for k in K})
        D_ik = self.p['D_ik']
        r_rt_k = self.p.get('r_rt_k', {})

        r_rt = {k: self._defuzz(r_rt_k.get(k, 0.0)) for k in K}
        q = {k: float(q_k.get(k, 1.0)) for k in K}

        self.forward_load = {}
        self.reverse_load = {}

        customers_from_D = set(i for (i, _k) in D_ik.keys())
        for i in customers_from_D:
            fw = 0.0
            rv = 0.0
            for k in K:
                d = self._defuzz(D_ik.get((i, k), 0.0))
                fw += q[k] * d
                rv += q[k] * r_rt[k] * d
            self.forward_load[i] = fw
            self.reverse_load[i] = rv

        if self.I:
            self.I = [i for i in self.I if i in customers_from_D]

    def _nearest_open(self, i, open_list):
        best, best_d = None, float('inf')
        for j in open_list:
            d = self.Dis[(i, j)]
            if d < best_d:
                best, best_d = j, d
        return best

    def _split_routes(self, depot, custs, order_keys, load_dict):
        if not custs:
            return [], 0.0
        idx = np.argsort(order_keys[custs])
        seq = [custs[k] for k in idx]
        routes = []
        cur = [depot]
        cur_load = 0.0
        total_dist = 0.0
        for i in seq:
            li = load_dict.get(i, 0.0)
            if cur_load + li > self.Q and len(cur) > 1:
                cur.append(depot)
                total_dist += self._route_distance(cur)
                routes.append(cur)
                cur = [depot, i]
                cur_load = li
            else:
                cur.append(i)
                cur_load += li
        cur.append(depot)
        total_dist += self._route_distance(cur)
        routes.append(cur)
        return routes, total_dist

    def _route_distance(self, route):
        d = 0.0
        for a, b in zip(route[:-1], route[1:]):
            d += self.Dis[(a, b)]
        return d

    def _decode(self, x):
        t = 0
        y_w = x[t:t+self.nW]; t += self.nW
        y_c = x[t:t+self.nC]; t += self.nC
        y_p = x[t:t+self.nP]; t += self.nP
        src_key = x[t:t+self.nI]; t += self.nI
        ord_fwd = x[t:t+self.nI]; t += self.nI
        ord_rev = x[t:t+self.nI]; t += self.nI

        open_W = [w for w, v in zip(self.W, y_w) if v >= 0.5]
        open_C = [c for c, v in zip(self.C, y_c) if v >= 0.5]
        open_P = [p for p, v in zip(self.P, y_p) if v >= 0.5]

        penalty = 0.0
        if len(open_W) == 0 and len(self.W) > 0:
            penalty += self.penalty_no_open
            if self.nW > 0:
                idx = int(np.argmax(y_w))
                open_W = [self.W[idx]]
        if len(open_C) == 0 and len(self.C) > 0:
            penalty += self.penalty_no_open
            if self.nC > 0:
                idx = int(np.argmax(y_c))
                open_C = [self.C[idx]]
        if len(open_P) == 0 and len(self.P) > 0:
            penalty += self.penalty_no_open
            if self.nP > 0:
                idx = int(np.argmax(y_p))
                open_P = [self.P[idx]]

        ord_fwd_map = {i: k for i, k in zip(self.I, ord_fwd)}
        ord_rev_map = {i: k for i, k in zip(self.I, ord_rev)}
        src_map = {i: s for i, s in zip(self.I, src_key)}

        custs_by_depot_fwd = defaultdict(list)
        custs_by_cc_rev = defaultdict(list)
        src_facility_of = {}
        cc_of = {}
        open_R = list(self.R)

        for i in self.I:
            use_W = True if (src_map[i] < 0.5 or len(open_R) == 0) else False
            if use_W and len(open_W) > 0:
                dep = self._nearest_open(i, open_W)
            elif len(open_R) > 0:
                dep = self._nearest_open(i, open_R)
            elif len(open_W) > 0:
                dep = self._nearest_open(i, open_W)
            else:
                penalty += self.penalty_no_open
                any_fac = self.W + self.R
                dep = self._nearest_open(i, any_fac)
            src_facility_of[i] = dep
            custs_by_depot_fwd[dep].append(i)

            if len(open_C) > 0:
                cc = self._nearest_open(i, open_C)
            else:
                any_c = self.C if len(self.C) > 0 else self.W + self.R
                cc = self._nearest_open(i, any_c)
            cc_of[i] = cc
            custs_by_cc_rev[cc].append(i)

        fwd_routes = {}
        fwd_km = 0.0
        for dep, custs in custs_by_depot_fwd.items():
            ok = {i: ord_fwd_map[i] for i in custs}
            routes, dist = self._split_routes(depot=dep, custs=custs, order_keys=_KeyAdapter(ok), load_dict=self.forward_load)
            fwd_routes[dep] = routes
            fwd_km += dist

        rev_routes = {}
        rev_km = 0.0
        for cc, custs in custs_by_cc_rev.items():
            ok = {i: ord_rev_map[i] for i in custs}
            routes, dist = self._split_routes(depot=cc, custs=custs, order_keys=_KeyAdapter(ok), load_dict=self.reverse_load)
            rev_routes[cc] = routes
            rev_km += dist

        n_fwd_veh = sum(len(rts) for rts in fwd_routes.values())
        n_rev_veh = sum(len(rts) for rts in rev_routes.values())
        vehicle_cost = self.c_km * (fwd_km + rev_km) + self.F_del * (n_fwd_veh + n_rev_veh)
        fixed_cost = sum(self.F_w[w] for w in open_W) + sum(self.F_c[c] for c in open_C) + sum(self.F_p[p] for p in open_P)

        cap_penalty = 0.0
        load_by_w = defaultdict(float)
        load_by_r = defaultdict(float)
        for dep, custs in custs_by_depot_fwd.items():
            if dep in self.W:
                load_by_w[dep] += sum(self.forward_load.get(i, 0.0) for i in custs)
            elif dep in self.R:
                load_by_r[dep] += sum(self.forward_load.get(i, 0.0) for i in custs)
        for w, L in load_by_w.items():
            overflow = max(0.0, L - float(self.Cap_w[w]))
            cap_penalty += self.penalty_capacity * overflow
        for r, L in load_by_r.items():
            overflow = max(0.0, L - float(self.Cap_r[r]))
            cap_penalty += self.penalty_capacity * overflow
        load_by_c = defaultdict(float)
        for cc, custs in custs_by_cc_rev.items():
            load_by_c[cc] += sum(self.reverse_load.get(i, 0.0) for i in custs)
        for c, L in load_by_c.items():
            overflow = max(0.0, L - float(self.Cap_c[c]))
            cap_penalty += self.penalty_capacity * overflow

        total_cost = vehicle_cost + fixed_cost + penalty + cap_penalty

        return {
            "open_W": open_W, "open_C": open_C, "open_P": open_P,
            "assign_src": src_facility_of, "assign_cc": cc_of,
            "fwd_routes": fwd_routes, "rev_routes": rev_routes,
            "vehicle_km": fwd_km + rev_km,
            "n_vehicles": n_fwd_veh + n_rev_veh,
            "cost_components": {
                "vehicle_cost": vehicle_cost,
                "fixed_cost": fixed_cost,
                "penalty_no_open": penalty,
                "penalty_capacity": cap_penalty,
            },
            "total_cost": total_cost
        }

    def _decode_to_chromosome(self, x):
        # Threshold continuous vector to GA-like chromosome
        t = 0
        y_w = [1 if v >= 0.5 else 0 for v in x[t:t+self.nW]]; t += self.nW
        y_c = [1 if v >= 0.5 else 0 for v in x[t:t+self.nC]]; t += self.nC
        y_p = [1 if v >= 0.5 else 0 for v in x[t:t+self.nP]]; t += self.nP
        # map last scalar to nearest h in H
        if len(self.H) == 0:
            h_val = 0
        else:
            idx = int(min(len(self.H)-1, max(0, round(float(x[t]) * (len(self.H)-1)))))
            h_val = self.H[idx]
        return y_w + y_c + y_p + [h_val]

    def _objective(self, x):
        chrom = self._decode_to_chromosome(x)
        z, _flows = evaluate_fitness(chrom, self.p)
        return z[0]

    def solve(self, verbose=True):
        n, D = self.n_particles, self.dim
        X = self.rng.random((n, D))
        V = self.rng.uniform(-self.vmax, self.vmax, size=(n, D)) * 0.1
        fit = np.array([self._objective(x) for x in X])
        pbest = X.copy(); pfit = fit.copy()
        gidx = int(np.argmin(pfit)); gbest = pbest[gidx].copy(); gfit = pfit[gidx]
        history = [gfit]
        archive = []  # store improved solutions' key metrics for plotting multiple points
        for t in range(self.iters):
            r1 = self.rng.random((n, D)); r2 = self.rng.random((n, D))
            V = self.chi * ( self.w*V + self.c1*r1*(pbest - X) + self.c2*r2*(gbest - X) )
            V = np.clip(V, -self.vmax, self.vmax)
            X = np.clip(X + V, 0.0, 1.0)
            fit = np.array([self._objective(x) for x in X])
            improved = fit < pfit
            pbest[improved] = X[improved]
            pfit[improved] = fit[improved]
            gidx = int(np.argmin(pfit))
            if pfit[gidx] + 1e-12 < gfit:
                gfit = pfit[gidx]; gbest = pbest[gidx].copy()
                # snapshot improved GA-evaluated objective triple
                snap_chrom = self._decode_to_chromosome(gbest)
                snap_z, _ = evaluate_fitness(snap_chrom, self.p)
                archive.append({
                    "total_cost": float(snap_z[0]),
                    "vehicle_km": float(snap_z[1]),
                    "n_vehicles": float(snap_z[2])
                })
            history.append(gfit)
            if verbose and (t % max(1, self.iters//10) == 0):
                print(f"iter {t:4d}  best_cost={gfit:.4f}")
        # finalize best info using GA evaluation for consistency
        best_chrom = self._decode_to_chromosome(gbest)
        best_z, best_flows = evaluate_fitness(best_chrom, self.p)
        # store archive of objective triples instead of proxies
        archive_z = []
        for s in archive:
            archive_z.append((s["total_cost"], s["vehicle_km"], s["n_vehicles"]))
        # derive open sets and chosen_h
        len_yw, len_yc = self.nW, self.nC
        open_w = [self.W[i] for i, g in enumerate(best_chrom[0:len_yw]) if g]
        open_c = [self.C[i] for i, g in enumerate(best_chrom[len_yw:len_yw+len_yc]) if g]
        open_p = [self.P[i] for i, g in enumerate(best_chrom[len_yw+len_yc:-1]) if g]
        chosen_h = best_chrom[-1]
        # estimate routing stats for display
        stats = _estimate_metaheuristic_routing_stats(self.p, self.p.get('demand_mode','mean'), chosen_h, open_c)
        best_plan = {
            "chromosome": best_chrom,
            "z": best_z,
            "flows": best_flows,
            "open_W": open_w,
            "open_C": open_c,
            "open_P": open_p,
            "chosen_h": chosen_h,
            "vehicle_km": float(stats.get('delivery_km', 0.0) + stats.get('pickup_km', 0.0)) if isinstance(stats, dict) else 0.0,
            "n_vehicles": int(stats.get('vehicles', 0)) if isinstance(stats, dict) else 0,
            "history": np.array(history),
            "x": gbest,
            "archive_z": archive_z
        }
        return best_plan

class MOPSO:
    """
    Multi-Objective PSO producing a Pareto front with the same format as GA solutions:
      returns: list of tuples (chromosome, (Z1,Z2,Z3), flows)
    Objectives are computed via evaluate_fitness to stay identical to GA.
    """
    def __init__(self, params, n_particles=120, iters=2000, seed=42,
                 c1=2.05, c2=2.05, constriction=True, vmax=0.25, archive_size=100):
        self.p = params
        self.rng = np.random.default_rng(seed)
        self.n_particles = n_particles
        self.iters = iters
        self.c1, self.c2 = c1, c2
        self.vmax = vmax
        self.archive_size = archive_size
        if constriction:
            phi = c1 + c2
            if phi <= 4:
                raise ValueError("For constriction PSO, require c1+c2 > 4.")
            self.chi = 2.0 / abs(2 - phi - np.sqrt(phi**2 - 4*phi))
            self.w = 1.0
        else:
            self.chi = 1.0
            self.w = 0.9

        # GA-aligned chromosome structure
        self.W = list(self.p.get('W', []))
        self.C = list(self.p.get('C', []))
        self.P = list(self.p.get('P', []))
        self.H = list(self.p.get('H', []))
        self.nW, self.nC, self.nP = len(self.W), len(self.C), len(self.P)
        self.dim = self.nW + self.nC + self.nP + 1

    def _decode_to_chromosome(self, x):
        t = 0
        y_w = [1 if v >= 0.5 else 0 for v in x[t:t+self.nW]]; t += self.nW
        y_c = [1 if v >= 0.5 else 0 for v in x[t:t+self.nC]]; t += self.nC
        y_p = [1 if v >= 0.5 else 0 for v in x[t:t+self.nP]]; t += self.nP
        if len(self.H) == 0:
            h_val = 0
        else:
            idx = int(min(len(self.H)-1, max(0, round(float(x[t]) * (len(self.H)-1)))))
            h_val = self.H[idx]
        return y_w + y_c + y_p + [h_val]

    @staticmethod
    def _dominates(a_obj, b_obj):
        # Minimize Z1, Z2; Maximize Z3
        return ((a_obj[0] <= b_obj[0] and a_obj[1] <= b_obj[1] and a_obj[2] >= b_obj[2]) and
                (a_obj[0] < b_obj[0] or  a_obj[1] < b_obj[1] or  a_obj[2] > b_obj[2]))

    def _update_archive(self, archive, candidate):
        # candidate: (chrom, obj, flows)
        c_obj = candidate[1]
        # remove dominated ones
        new_arch = []
        dominated = False
        for sol in archive:
            s_obj = sol[1]
            if self._dominates(s_obj, c_obj):
                dominated = True
                break
            if not self._dominates(c_obj, s_obj):
                new_arch.append(sol)
        if not dominated:
            new_arch.append(candidate)
        # bound size by crowding (simple: keep top by crowding distance along 3D)
        if len(new_arch) > self.archive_size:
            # compute crowding
            idxs = list(range(len(new_arch)))
            cd = {i: 0.0 for i in idxs}
            for m in range(3):
                reverse = (m == 2)
                order = sorted(idxs, key=lambda i: new_arch[i][1][m], reverse=reverse)
                cd[order[0]] = cd[order[-1]] = float('inf')
                vals = [new_arch[i][1][m] for i in order]
                vmin, vmax = vals[0], vals[-1]
                rng = vmax - vmin
                if rng <= 1e-12:
                    continue
                for k in range(1, len(order)-1):
                    prev_v, next_v = new_arch[order[k-1]][1][m], new_arch[order[k+1]][1][m]
                    cd[order[k]] += (next_v - prev_v) / rng
            order = sorted(idxs, key=lambda i: cd[i], reverse=True)
            new_arch = [new_arch[i] for i in order[:self.archive_size]]
        return new_arch

    def _select_gbest_from_archive(self, archive):
        # tournament pick by crowding to encourage spread
        if not archive:
            return None
        if len(archive) == 1:
            return archive[0][0]
        a, b = self.rng.choice(len(archive), size=2, replace=False)
        return archive[a][0] if self.rng.random() < 0.5 else archive[b][0]

    def solve(self, verbose=True, time_limit=None):
        n, D = self.n_particles, self.dim
        X = self.rng.random((n, D))
        V = self.rng.uniform(-self.vmax, self.vmax, size=(n, D)) * 0.1
        # evaluate
        chroms = [self._decode_to_chromosome(x) for x in X]
        evals = [evaluate_fitness(c, self.p) for c in chroms]
        # pbest stores x and obj
        pbest_X = X.copy()
        pbest_obj = [e[0] for e in evals]
        pbest_flows = [e[1] for e in evals]
        # archive
        archive = []
        for c, e in zip(chroms, evals):
            cand = (c, e[0], e[1])
            archive = self._update_archive(archive, cand)

        start_time = time.time()
        for t in range(self.iters):
            # pick gbest from archive per particle
            gbest_X = []
            for _ in range(n):
                g_chrom = self._select_gbest_from_archive(archive)
                if g_chrom is None:
                    gbest_X.append(self.rng.random(D))
                else:
                    # map chromosome to continuous proxy for velocity calc
                    # 1 for open, 0 for closed; last dim as normalized index
                    cont = np.zeros(D, dtype=float)
                    t0 = 0
                    for i, v in enumerate(g_chrom[0:self.nW]): cont[t0+i] = float(v)
                    t0 += self.nW
                    for i, v in enumerate(g_chrom[self.nW:self.nW+self.nC]): cont[t0+i] = float(v)
                    t0 += self.nC
                    for i, v in enumerate(g_chrom[self.nW+self.nC:self.nW+self.nC+self.nP]): cont[t0+i] = float(v)
                    t0 += self.nP
                    if len(self.H) > 1:
                        idx = self.H.index(g_chrom[-1]) if g_chrom[-1] in self.H else 0
                        cont[t0] = idx / float(len(self.H)-1)
                    else:
                        cont[t0] = 0.0
                    gbest_X.append(cont)
            gbest_X = np.array(gbest_X)

            r1 = self.rng.random((n, D)); r2 = self.rng.random((n, D))
            V = self.chi * ( self.w*V + self.c1*r1*(pbest_X - X) + self.c2*r2*(gbest_X - X) )
            V = np.clip(V, -self.vmax, self.vmax)
            X = np.clip(X + V, 0.0, 1.0)

            # evaluate
            chroms = [self._decode_to_chromosome(x) for x in X]
            evals = [evaluate_fitness(c, self.p) for c in chroms]

            # update pbest (Pareto comparison vs existing pbest)
            for i in range(n):
                cur_obj = evals[i][0]
                old_obj = pbest_obj[i]
                if self._dominates(cur_obj, old_obj):
                    pbest_X[i] = X[i].copy()
                    pbest_obj[i] = cur_obj
                    pbest_flows[i] = evals[i][1]
            # update archive
            for c, e in zip(chroms, evals):
                cand = (c, e[0], e[1])
                archive = self._update_archive(archive, cand)

            if verbose and (t % max(1, self.iters//10) == 0):
                print(f"iter {t:4d}  archive_size={len(archive)}")
            if time_limit is not None and (time.time() - start_time) >= float(time_limit):
                if verbose:
                    print(f"Time limit {time_limit}s reached at iteration {t}. Returning current archive.")
                break

        # return archive in GA format: (chromosome, (Z1,Z2,Z3), flows)
        return archive

def display_pso_result(best: dict, params: dict, method_name: str = "Particle Swarm Optimization (PSO)"):
    print("\n" + "="*80 + f"\n5. FINAL RESULTS: {method_name}\n" + "="*80)
    print("\n>> OBJECTIVE VALUES:")
    z1, z2, z3 = best.get('z', (float('nan'), float('nan'), float('nan')))
    print(f"  - Z1 (Total Cost):             {z1:>15,.2f}")
    print(f"  - Z2 (Carbon Emissions):       {z2:>15,.2f}")
    print(f"  - Z3 (Customer Satisfaction):  {z3:>15,.2f}")
    print("\n>> CHOSEN FACILITY LOCATIONS:")
    if best.get("open_W"):
        print("  - Warehouses to Open:")
        for w_id in sorted(best.get("open_W", [])):
            lat, lon = params['all_locations'][w_id]
            print(f"    - {w_id:<4} at (Lat: {lat:.4f}, Lon: {lon:.4f})")
    if best.get("open_C"):
        print("  - Collection Centers to Open:")
        for c_id in sorted(best.get("open_C", [])):
            lat, lon = params['all_locations'][c_id]
            print(f"    - {c_id:<4} at (Lat: {lat:.4f}, Lon: {lon:.4f})")
    if best.get("open_P"):
        print("  - Repair Centers to Open:")
        for p_id in sorted(best.get("open_P", [])):
            lat, lon = params['all_locations'][p_id]
            print(f"    - {p_id:<4} at (Lat: {lat:.4f}, Lon: {lon:.4f})")
    print("\n>> ROUTING SUMMARY (Greedy true tours):")
    print(f"  - Vehicles used (total): {best.get('n_vehicles', 0)}")
    print(f"  - Total vehicle distance: {best.get('vehicle_km', 0.0):,.2f} km")
    # Diagnostic: compute a MILP-like star routing cost approximation for fair comparison
    try:
        demand_mode = params.get('demand_mode', 'mean')
        beta = params.get('beta', 0.5)
        chosen_h = best.get('chosen_h', list(params.get('H', [0]))[0])
        open_c = best.get('open_C', [])
        # per-customer delivery and pickup loads (to filter zero-load customers)
        d_i = {}
        p_i = {}
        for i in params['I']:
            # deliveries
            total_d = 0.0
            total_p = 0.0
            for k in params['K']:
                dem = params['D_ik'].get((i, k))
                if not dem:
                    continue
                v = dem.get_value(demand_mode)
                total_d += v
                rr = params['r_rt_k'][k].get_value(demand_mode)
                adj = max(0.0, min(1.0, rr + beta * params['alpha_h'][chosen_h]))
                total_p += v * adj
            d_i[i] = total_d
            p_i[i] = total_p
        # star distance: R->i and C->i using nearest facilities
        def nearest(node_id_list, i):
            return min(node_id_list, key=lambda nid: params['Dis_ab'][(nid, i)]) if node_id_list else None
        star_km = 0.0
        for i in params['I']:
            if d_i[i] > 1e-9 and params['R']:
                r = nearest(params['R'], i)
                star_km += 2.0 * params['Dis_ab'][(r, i)]
            if p_i[i] > 1e-9 and open_c:
                c = nearest(open_c, i)
                star_km += 2.0 * params['Dis_ab'][(c, i)]
        c_km = float(params.get('c_km', 0.0))
        F_del = float(params.get('F_del', 0.0))
        # approximate comparable Z1: replace tour vehicle terms with star distance
        delivery_km = float(best.get('vehicle_km', 0.0))
        vehicles = float(best.get('n_vehicles', 0))
        z1_tour = float(z1)
        z1_star_approx = z1_tour - c_km * delivery_km - F_del * vehicles + c_km * star_km
        print(f"  - Z1 (with star-routing approx): {z1_star_approx:>15,.2f}  [diagnostic]")
    except Exception:
        pass
    # Also plot solutions in objective space using a proxy mapping to Z1, Z2, Z3
    try:
        # Build proxy objectives consistent with other methods (cost minimize, emissions minimize, satisfaction maximize)
        series = best.get('archive_z', [])
        z1_list = [z1]
        z2_list = [z2]
        z3_list = [z3]
        for triple in series:
            try:
                z1_list.append(float(triple[0]))
                z2_list.append(float(triple[1]))
                z3_list.append(float(triple[2]))
            except Exception:
                continue
        fig = plt.figure(figsize=(10, 7))
        ax = fig.add_subplot(111, projection='3d')
        sc = ax.scatter(z1_list, z2_list, z3_list, c=z3_list, cmap='viridis', marker='o', s=70, alpha=0.8, edgecolors='k')
        ax.set_title(f'{method_name} — Solutions in Objective Space')
        ax.set_xlabel('Z1: Total Cost (Min)')
        ax.set_ylabel('Z2: Carbon Emissions (Min)')
        ax.set_zlabel('Z3: Customer Satisfaction (Max)')
        fig.colorbar(sc, label='Z3')
        ax.view_init(elev=20., azim=-60)
        plt.tight_layout()
        plt.show()
    except Exception as e:
        print(f"[warn] Could not plot PSO 3D point: {e}")

# =============================================================================
# --- SECTION 6: MAIN EXECUTION CONTROLLER ---
# =============================================================================
if __name__ == '__main__':
    EXCEL_FILE_PATH = "Fuzzy-Data-Input-sample.xlsx"  # Use the fuzzy data file

    # --- Get user input for demand mode ---
    while True:
        mode = input("Enter demand mode (min, mean, max): ").lower().strip()
        if mode in ['min', 'mean', 'max']:
            demand_mode = mode
            break
        else:
            print("Invalid mode. Please choose 'min', 'mean', or 'max'.")

    # --- Setup parameters with the chosen mode ---
    data_manager = DataManager(EXCEL_FILE_PATH)
    params = data_manager.load_all_data(demand_mode=demand_mode)

    while True:
        print("\nPlease choose a solution method:")
        print("  1: Genetic Algorithm (NSGA-II) - Fast, Heuristic (with true tours for routing)")
        print("  2: Hybrid GA + Simulated Annealing - Slower, Potentially Better Heuristic (with true tours)")
        print("  3: e-Constraint Method - Exact on flows + star routing approximation")
        print("  4: Multi-Objective PSO (MOPSO) - Pareto front (with true tours)")
        print("  Q: Quit")
        choice = input("Enter your choice (1, 2, 3, 4, or Q): ").strip().upper()

        solutions, method_name = None, ""

        if choice == '1':
            method_name = "Genetic Algorithm"
            solver = GeneticAlgorithm(params, pop_size=200, generations=150)
            solutions = solver.run()
            break
        elif choice == '2':
            method_name = "Hybrid GA-SA"
            solver = HybridGASA(params, pop_size=50, generations=150)
            solutions = solver.run()
            break
        elif choice == '3':
            method_name = "e-Constraint Method"
            solutions = solve_with_e_constraint(params, num_steps=5)
            break
        elif choice == '4':
            method_name = "MOPSO"
            mopso = MOPSO(params, n_particles=120, iters=1000, seed=42)
            solutions = mopso.solve(verbose=True)
            break
        elif choice == 'Q':
            print("Exiting program.")
            sys.exit(0)
        else:
            print("\nInvalid choice. Please enter 1, 2, 3, 4, or Q.\n")

    if solutions is not None:
        display_results(solutions, params, method_name)
    else:
        print(f"\nThe {method_name} method did not return any solutions.")
