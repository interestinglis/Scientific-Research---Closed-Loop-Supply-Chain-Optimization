# =============================================================================
# --- WEB APPLICATION FOR CLOSED-LOOP SUPPLY CHAIN OPTIMIZER ---
# =============================================================================
import os
import tempfile
from flask import Flask, render_template, request, jsonify, send_from_directory
import pandas as pd
from haversine import haversine, Unit
import random
import math
import plotly.graph_objects as go
import plotly.express as px
import numpy as np
import sys
import json
import time

# PuLP is an optional dependency for the e-Constraint method
try:
    from pulp import LpProblem, LpVariable, lpSum, LpMinimize, LpMaximize, value
    PULP_AVAILABLE = True
except ImportError:
    PULP_AVAILABLE = False

# =============================================================================
# --- IMPORT EXISTING LOGIC (ADAPTED FOR WEB) ---
# =============================================================================

# =============================================================================
# --- EMBEDDED LOGIC FROM ORIGINAL FILE (ADAPTED FOR WEB) ---
# =============================================================================

class FuzzyNumber:
    """A class to represent a triangular fuzzy number (a, m, b) and handle its defuzzification."""
    def __init__(self, a, m, b):
        self.a = float(a)  # Minimum value
        self.m = float(m)  # Most likely value
        self.b = float(b)  # Maximum value

    def get_value(self, mode='mean'):
        """Returns a crisp value from the fuzzy number based on the mode."""
        if mode == 'min':
            return self.a
        elif mode == 'max':
            return self.b
        elif mode == 'mean':
            return (self.a + self.m + self.b) / 3
        else:  # Default to mean for safety
            return (self.a + self.m + self.b) / 3

    def __repr__(self):
        return f"({self.a}, {self.m}, {self.b})"

class DataManager:
    """Handles all data loading and preparation from the specified Excel file."""
    def __init__(self, file_path):
        self.file_path = file_path
        self.params = {}

    def load_all_data(self, demand_mode='mean'):
        """Orchestrates the loading of all data from the Excel file."""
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
            self._read_routing_params()
            self._set_assumed_parameters()
            return self.params
        except Exception as e:
            raise Exception(f"Error loading data: {str(e)}")

    def _parse_tuple(self, s):
        """Helper function to parse string tuples '(a,m,b)' into numbers."""
        if isinstance(s, (int, float)):
             return s, s, s # Return as triangular fuzzy number with same values
        try:
            # Clean the string and handle various separators
            cleaned = str(s).strip().strip('()')
            parts = []
            for part in cleaned.replace(' ', '').split(','):
                if part:  # Skip empty parts
                    parts.append(part)
            
            # If we still don't have 3 parts, try splitting by other separators
            if len(parts) != 3:
                temp_parts = cleaned.replace(' ', '').split('.')
                if len(temp_parts) == 4:  # Likely case: (0.1. 0.2. 0.3)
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
        all_nodes = (self.params['M'] + self.params['W'] + self.params['R'] + self.params['I'] + self.params['C'] + self.params['P'] + self.params['N'])
        self.params['Dis_ab'] = { (n1, n2): haversine(self.params['all_locations'][n1], self.params['all_locations'][n2], unit=Unit.KILOMETERS) if n1 != n2 else 0 for n1 in all_nodes for n2 in all_nodes }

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
        # defaults
        self.params['q_k'] = {k: 1.0 for k in self.params['K']}
        self.params['Q'] = 200.0
        self.params['c_km'] = 5.0
        self.params['F_del'] = 30.0
        self.params['co2_dist'] = 1.0

        try:
            df = pd.read_excel(self.file_path, sheet_name='Routing')
            # per-product vehicle footprint (volume/weight factor)
            if 'Product' in df.columns and 'q_k' in df.columns:
                for _, row in df[['Product', 'q_k']].dropna().iterrows():
                    self.params['q_k'][row['Product']] = float(row['q_k'])
            # scalars
            for name in ['Q', 'c_km', 'F_del', 'co2_dist']:
                sub = df[df.get('Name', pd.Series(dtype=str)) == name]
                if not sub.empty:
                    self.params[name] = float(sub.iloc[0]['Value'])
        except Exception:
            # silently keep defaults
            pass

    def _set_assumed_parameters(self):
        self.params['gamma1'], self.params['gamma2'] = 1.5, 2.5
        self.params['lambda3'], self.params['lambda4'], self.params['lambda0'] = 0.4, 0.6, 100
        self.params['H'] = [0, 1, 2]
        self.params['P_h'] = {0: 5, 1: 10, 2: 15}
        self.params['alpha_h'] = {h: 1 - np.exp(-0.1 * p) for h, p in self.params['P_h'].items()}
        # Price elasticity for returns
        self.params['beta'] = 0.5
        # Back-compat alias for older API field name
        self.params['return_rate_multiplier'] = self.params['beta']

def _build_greedy_routes_for_depots(assignments, load_dict, Q, Dis_ab):
    """Build simple capacity-feasible routes for each depot using nearest-neighbor heuristic.
    assignments: dict {depot: [customers]}
    load_dict: dict {customer: load}
    Q: vehicle capacity
    Dis_ab: distance matrix
    Returns: total_distance_km, vehicle_count
    """
    total_km = 0.0
    total_veh = 0
    for depot, custs in assignments.items():
        pending = [i for i in custs if load_dict.get(i, 0.0) > 1e-9]
        for i in pending:
            if load_dict[i] > Q + 1e-9:
                return float('inf'), float('inf')
        while pending:
            total_veh += 1
            route_capacity = Q
            current = depot
            route_km = 0.0
            while True:
                feasible = [i for i in pending if load_dict[i] <= route_capacity + 1e-9]
                if not feasible:
                    route_km += Dis_ab[(current, depot)]
                    total_km += route_km
                    break
                next_c = min(feasible, key=lambda i: Dis_ab[(current, i)])
                route_km += Dis_ab[(current, next_c)]
                route_capacity -= load_dict[next_c]
                current = next_c
                pending.remove(next_c)
    return total_km, total_veh


def evaluate_fitness(chromosome, params):
    """Evaluate chromosome with routing costs/emissions and VRP-style tours."""
    len_yw, len_yc = len(params['W']), len(params['C'])
    open_w = [params['W'][i] for i, g in enumerate(chromosome[0:len_yw]) if g]
    open_c = [params['C'][i] for i, g in enumerate(chromosome[len_yw:len_yw+len_yc]) if g]
    open_p = [params['P'][i] for i, g in enumerate(chromosome[len_yw+len_yc:-1]) if g]
    chosen_h = chromosome[-1]
    if not all([open_w, open_c, open_p]):
        return (float('inf'), float('inf'), -float('inf')), {}

    X, used_cap = {}, {n: 0 for n in params['M']+params['W']+params['R']+params['C']+params['P']}
    demand_mode = params['demand_mode']

    q_k = params.get('q_k', {k: 1.0 for k in params['K']})
    Q = params.get('Q', 999999.0)
    c_km = params.get('c_km', 0.0)
    F_del = params.get('F_del', 0.0)
    co2_dist = params.get('co2_dist', 0.0)
    beta = params.get('beta', 0.5)

    # FORWARD FLOW and assignments to retailers
    assign_r_to_i = {}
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

    # REVERSE FLOW and assignments to collection centers
    assign_c_to_i = {}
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

    # Capacity check
    if any(used_cap[m] > params['Cap_m'][m] for m in params['M']) or \
       any(used_cap[w] > params['Cap_w'][w] for w in open_w) or \
       any(used_cap[r] > params['Cap_r'][r] for r in params['R']) or \
       any(used_cap[c] > params['Cap_c'][c] for c in open_c) or \
       any(used_cap[p] > params['Cap_p'][p] for p in open_p):
        return (float('inf'), float('inf'), -float('inf')), {}

    # Base costs/emissions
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

    # Routing layer: compute loads and greedy routes
    d_i = {}
    for i in params['I']:
        total = 0.0
        for k in params['K']:
            dem = params['D_ik'].get((i, k))
            if dem:
                total += q_k.get(k, 1.0) * dem.get_value(demand_mode)
        d_i[i] = total

    p_i = {}
    for i in params['I']:
        total = 0.0
        for k in params['K']:
            dem = params['D_ik'].get((i, k))
            if dem:
                rr = params['r_rt_k'][k].get_value(demand_mode)
                adj = max(0.0, min(1.0, rr + beta * params['alpha_h'][chosen_h]))
                total += q_k.get(k, 1.0) * dem.get_value(demand_mode) * adj
        p_i[i] = total

    assign_R = {}
    for i, r in assign_r_to_i.items():
        if d_i[i] > 1e-9:
            assign_R.setdefault(r, []).append(i)

    assign_C = {}
    for i, c in assign_c_to_i.items():
        if p_i[i] > 1e-9:
            assign_C.setdefault(c, []).append(i)

    del_km, del_veh = _build_greedy_routes_for_depots(assign_R, d_i, Q, params['Dis_ab'])
    pic_km, pic_veh = _build_greedy_routes_for_depots(assign_C, p_i, Q, params['Dis_ab'])
    if math.isinf(del_km) or math.isinf(pic_km):
        return (float('inf'), float('inf'), -float('inf')), {}

    routing_km = del_km + pic_km
    routing_veh = del_veh + pic_veh

    Z1 = fixed_cost + ship_cost + handle_cost + buyback_cost + (c_km * routing_km) + (F_del * routing_veh)
    Z2 = prod_emission + ship_emission - recycle_savings - reuse_savings + (co2_dist * routing_km)
    Z3 = satisfaction_from_returns + (params['lambda0'] * params['alpha_h'][chosen_h])
    return (Z1, Z2, Z3), X

# Build explicit route sequences per depot for visualization
def _build_greedy_routes(assignments: dict, loads: dict, Q: float, Dis_ab: dict):
    """Return dict[depot] -> list of routes (each route: [depot, i1, ..., depot])."""
    routes = {}
    for depot, custs in assignments.items():
        pending = [i for i in custs if loads.get(i, 0.0) > 1e-9]
        depot_routes = []
        while pending:
            capacity = Q
            route = [depot]
            current = depot
            while True:
                feasible = [i for i in pending if loads[i] <= capacity + 1e-9]
                if not feasible:
                    route.append(depot)
                    break
                nxt = min(feasible, key=lambda i: Dis_ab[(current, i)])
                route.append(nxt)
                capacity -= loads[nxt]
                current = nxt
                pending.remove(nxt)
            depot_routes.append(route)
        routes[depot] = depot_routes
    return routes

class GeneticAlgorithm:
    def __init__(self, params, pop_size=500, generations=500, crossover_rate=0.9, mutation_rate=0.05, time_limit=None):
        self.params, self.pop_size, self.generations = params, pop_size, generations
        self.crossover_rate, self.mutation_rate = crossover_rate, mutation_rate
        self.len_yw, self.len_yc, self.len_yp = len(params['W']), len(params['C']), len(params['P'])
        self.chromosome_length = self.len_yw + self.len_yc + self.len_yp
        self.time_limit = time_limit  # Time limit in seconds
        self.best_solutions = []  # Track best solutions found so far
    def generate_individual(self):
        chromosome = [random.randint(0, 1) for _ in range(self.chromosome_length)]
        
        # Ensure at least one facility is selected in each category, but add more diversity
        if not any(chromosome[0:self.len_yw]): 
            # Select 1-3 random warehouses
            num_warehouses = random.randint(1, min(3, self.len_yw))
            selected_warehouses = random.sample(range(self.len_yw), num_warehouses)
            for w in selected_warehouses:
                chromosome[w] = 1
                
        if not any(chromosome[self.len_yw:self.len_yw + self.len_yc]): 
            # Select 1-2 random collection centers
            num_collection = random.randint(1, min(2, self.len_yc))
            selected_collection = random.sample(range(self.len_yw, self.len_yw + self.len_yc), num_collection)
            for c in selected_collection:
                chromosome[c] = 1
                
        if not any(chromosome[self.len_yw + self.len_yc:]): 
            # Select 1-2 random repair centers
            num_repair = random.randint(1, min(2, self.len_yp))
            selected_repair = random.sample(range(self.len_yw + self.len_yc, self.chromosome_length), num_repair)
            for p in selected_repair:
                chromosome[p] = 1
                
        chromosome.append(random.choice(self.params['H']))
        return chromosome
    def non_dominated_sort(self, population_with_fitness):
        pop_indices, fronts = list(range(len(population_with_fitness))), []
        while pop_indices:
            current_front_indices, temp_pop_indices = [], list(pop_indices)
            for p_idx in temp_pop_indices:
                is_dominated = False
                for q_idx in temp_pop_indices:
                    if p_idx == q_idx: continue
                    p_fit, q_fit = population_with_fitness[p_idx][1], population_with_fitness[q_idx][1]
                    if (q_fit[0] <= p_fit[0] and q_fit[1] <= p_fit[1] and q_fit[2] >= p_fit[2]) and \
                       (q_fit[0] < p_fit[0] or q_fit[1] < p_fit[1] or q_fit[2] > p_fit[2]):
                        is_dominated = True; break
                if not is_dominated: current_front_indices.append(p_idx)
            fronts.append(current_front_indices)
            for idx in current_front_indices: pop_indices.remove(idx)
        return fronts
    def crowding_distance(self, front, population_with_fitness):
        distances = {idx: 0 for idx in front}
        if len(front) <= 2: return {idx: float('inf') for idx in front}
        for m in range(3):
            sorted_front = sorted(front, key=lambda idx: population_with_fitness[idx][1][m], reverse=(m == 2))
            distances[sorted_front[0]] = distances[sorted_front[-1]] = float('inf')
            obj_min, obj_max = population_with_fitness[sorted_front[0]][1][m], population_with_fitness[sorted_front[-1]][1][m]
            if obj_max == obj_min: continue
            for i in range(1, len(sorted_front) - 1):
                prev_obj, next_obj = population_with_fitness[sorted_front[i-1]][1][m], population_with_fitness[sorted_front[i+1]][1][m]
                distances[sorted_front[i]] += (next_obj - prev_obj) / (obj_max - obj_min)
        return distances
    def selection(self, population_with_fitness, fronts):
        parents, rank_map = [], {}
        for rank, front in enumerate(fronts):
            distances = self.crowding_distance(front, population_with_fitness)
            for idx in front: rank_map[idx] = (rank, distances[idx])
        for _ in range(self.pop_size):
            p1_idx, p2_idx = random.sample(list(range(len(population_with_fitness))), 2)
            p1_rank, p1_dist = rank_map[p1_idx]
            p2_rank, p2_dist = rank_map[p2_idx]
            if p1_rank < p2_rank: parents.append(population_with_fitness[p1_idx][0])
            elif p2_rank < p1_rank: parents.append(population_with_fitness[p2_idx][0])
            elif p1_dist > p2_dist: parents.append(population_with_fitness[p1_idx][0])
            else: parents.append(population_with_fitness[p2_idx][0])
        return parents
    def crossover(self, p1, p2):
        c1, c2 = list(p1), list(p2)
        if random.random() < self.crossover_rate:
            for i in range(self.chromosome_length):
                if random.random() < 0.5: c1[i], c2[i] = c2[i], c1[i]
            if random.random() < 0.5: c1[-1], c2[-1] = c2[-1], c1[-1]
        return c1, c2
    def mutate(self, chromosome):
        mutated = list(chromosome)
        
        # Standard bit-flip mutation
        for i in range(self.chromosome_length):
            if random.random() < self.mutation_rate: 
                mutated[i] = 1 - mutated[i]
        
        # Additional strategic mutations for diversity
        if random.random() < self.mutation_rate * 2:  # Higher chance for strategic mutation
            # Randomly select one facility type to modify
            facility_type = random.choice(['warehouse', 'collection', 'repair'])
            
            if facility_type == 'warehouse' and self.len_yw > 1:
                # Toggle a random warehouse
                idx = random.randint(0, self.len_yw - 1)
                mutated[idx] = 1 - mutated[idx]
            elif facility_type == 'collection' and self.len_yc > 1:
                # Toggle a random collection center
                idx = random.randint(self.len_yw, self.len_yw + self.len_yc - 1)
                mutated[idx] = 1 - mutated[idx]
            elif facility_type == 'repair' and self.len_yp > 1:
                # Toggle a random repair center
                idx = random.randint(self.len_yw + self.len_yc, self.chromosome_length - 1)
                mutated[idx] = 1 - mutated[idx]
        
        # Pricing strategy mutation
        if random.random() < self.mutation_rate * 1.5: 
            mutated[-1] = random.choice(self.params['H'])
            
        # Ensure at least one facility is selected in each category
        if not any(mutated[0:self.len_yw]): 
            mutated[random.randint(0, self.len_yw - 1)] = 1
        if not any(mutated[self.len_yw:self.len_yw + self.len_yc]): 
            mutated[random.randint(self.len_yw, self.len_yw + self.len_yc - 1)] = 1
        if not any(mutated[self.len_yw + self.len_yc:-1]): 
            mutated[random.randint(self.len_yw + self.len_yc, self.chromosome_length - 1)] = 1
            
        return mutated
    def run(self):
        start_time = time.time()
        population = [self.generate_individual() for _ in range(self.pop_size)]
        
        for gen in range(self.generations):
            # Check time limit
            if self.time_limit and (time.time() - start_time) > self.time_limit:
                print(f"⏰ Time limit ({self.time_limit}s) reached at generation {gen}. Returning best solutions found so far.")
                break
                
            pop_with_fitness = [(chrom, *evaluate_fitness(chrom, self.params)) for chrom in population]
            fronts = self.non_dominated_sort(pop_with_fitness)
            
            # Store current best solutions
            if fronts:
                current_best = [pop_with_fitness[i] for i in fronts[0]]
                self.best_solutions = current_best
            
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
            
            # Print progress every 10 generations or when time is running out
            if (gen + 1) % 10 == 0 or (self.time_limit and (time.time() - start_time) > self.time_limit * 0.8):
                elapsed = time.time() - start_time
                remaining = self.time_limit - elapsed if self.time_limit else "∞"
                print(f"   GA Generation {gen + 1}/{self.generations} | Elapsed: {elapsed:.1f}s | Remaining: {remaining}")
        
        # Return best solutions found (either completed or time-limited)
        if self.best_solutions:
            elapsed_time = time.time() - start_time
            print(f"GA completed in {elapsed_time:.1f}s with {len(self.best_solutions)} solutions")
            return self.best_solutions
        else:
            # Fallback: evaluate final population
            final_pop_with_fitness = [(chrom, *evaluate_fitness(chrom, self.params)) for chrom in population]
            final_fronts = self.non_dominated_sort(final_pop_with_fitness)
            pareto_solutions = [final_pop_with_fitness[i] for i in final_fronts[0]] if final_fronts else []
            elapsed_time = time.time() - start_time
            print(f"GA completed in {elapsed_time:.1f}s with {len(pareto_solutions)} solutions")
            return pareto_solutions

class HybridGASA:
    def __init__(self, params, pop_size=500, generations=500, time_limit=None):
        self.params = params
        self.time_limit = time_limit
        # Allocate 70% of time to GA, 30% to SA refinement
        ga_time_limit = int(time_limit * 0.7) if time_limit else None
        self.ga = GeneticAlgorithm(params, pop_size=pop_size, generations=generations, time_limit=ga_time_limit)
        self.sa = SimulatedAnnealing(params)
    def run(self):
        hybrid_start_time = time.time()
        
        # GA Phase
        ga_solutions = self.ga.run()
        if not ga_solutions: return []
        
        ga_elapsed = time.time() - hybrid_start_time
        print(f"GA phase completed in {ga_elapsed:.1f}s")
        
        # Check if we have time for SA refinement
        if self.time_limit and ga_elapsed >= self.time_limit * 0.9:
            print("⏰ Not enough time remaining for SA refinement. Returning GA solutions.")
            return ga_solutions
        
        costs = [s[1][0] for s in ga_solutions if s[1][0] != float('inf')]
        emissions = [s[1][1] for s in ga_solutions if s[1][1] != float('inf')]
        satisfactions = [s[1][2] for s in ga_solutions if s[1][2] != -float('inf')]
        if not all([costs, emissions, satisfactions]):
            return ga_solutions
            
        objective_ranges = {'z1_min': min(costs), 'z1_max': max(costs), 'z2_min': min(emissions), 'z2_max': max(emissions), 'z3_min': min(satisfactions), 'z3_max': max(satisfactions)}
        
        # SA Refinement Phase with time tracking
        refined_solutions = []
        sa_start_time = time.time()
        
        for i, (chrom, _, _) in enumerate(ga_solutions):
            # Check remaining time for SA
            if self.time_limit:
                elapsed_total = time.time() - hybrid_start_time
                if elapsed_total >= self.time_limit:
                    print(f"⏰ Time limit reached during SA refinement at solution {i+1}/{len(ga_solutions)}")
                    break
            
            refined_chrom = self.sa.run(chrom, objective_ranges)
            refined_fitness, refined_flows = evaluate_fitness(refined_chrom, self.params)
            refined_solutions.append((refined_chrom, refined_fitness, refined_flows))
            
            # Progress report
            if (i + 1) % 5 == 0:
                sa_elapsed = time.time() - sa_start_time
                print(f"   SA refined {i+1}/{len(ga_solutions)} solutions in {sa_elapsed:.1f}s")
        
        combined_solutions = ga_solutions + refined_solutions
        final_front_indices = self.ga.non_dominated_sort(combined_solutions)[0]
        final_solutions = [combined_solutions[i] for i in final_front_indices]
        
        total_elapsed = time.time() - hybrid_start_time
        print(f"Hybrid GA-SA completed in {total_elapsed:.1f}s with {len(final_solutions)} solutions")
        return final_solutions

class SimulatedAnnealing:
    def __init__(self, params, t_initial=1000, t_final=1, alpha=0.95, max_tries=100):
        self.params, self.t_initial, self.t_final, self.alpha, self.max_tries = params, t_initial, t_final, alpha, max_tries
    def randomize_solution(self, chromosome):
        mutated = list(chromosome)
        # Toggle exactly one location gene
        idx = random.randint(0, len(mutated) - 2)
        mutated[idx] = 1 - mutated[idx]
        # Occasionally switch buy-back segment
        if random.random() < 0.2:
            mutated[-1] = random.choice(self.params['H'])
        return mutated
    def run(self, initial_solution, objective_ranges):
        current_solution, best_solution = initial_solution, initial_solution
        current_fitness, _ = evaluate_fitness(current_solution, self.params)
        t = self.t_initial
        z1_range, z2_range, z3_range = objective_ranges['z1_max'] - objective_ranges['z1_min'], objective_ranges['z2_max'] - objective_ranges['z2_min'], objective_ranges['z3_max'] - objective_ranges['z3_min']
        def calculate_energy(fitness):
            if any(r <= 0 for r in [z1_range, z2_range, z3_range]): return float('inf')
            norm_z1 = (fitness[0] - objective_ranges['z1_min']) / z1_range
            norm_z2 = (fitness[1] - objective_ranges['z2_min']) / z2_range
            norm_z3 = (objective_ranges['z3_max'] - fitness[2]) / z3_range
            return norm_z1 + norm_z2 + norm_z3
        current_energy = best_energy = calculate_energy(current_fitness)
        while t > self.t_final:
            for _ in range(self.max_tries):
                new_solution = self.randomize_solution(current_solution)
                new_fitness, _ = evaluate_fitness(new_solution, self.params)
                if new_fitness[0] == float('inf'): continue
                new_energy = calculate_energy(new_fitness)
                delta_energy = new_energy - current_energy
                if delta_energy < 0:
                    current_solution, current_energy = new_solution, new_energy
                    if current_energy < best_energy: best_solution, best_energy = new_solution, new_energy
                elif random.random() < math.exp(-delta_energy / t):
                    current_solution, current_energy = new_solution, new_energy
            t *= self.alpha
        return best_solution

# --- Multi-Objective PSO (MOPSO) embedded for web ---
class MOPSO:
    """
    Multi-Objective PSO that evaluates objectives via evaluate_fitness,
    returning a GA-compatible archive: list of (chromosome, (Z1,Z2,Z3), flows).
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
        # bound size by simple crowding distance in 3D
        if len(new_arch) > self.archive_size:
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
        if not archive:
            return None
        if len(archive) == 1:
            return archive[0][0]
        a, b = self.rng.choice(len(archive), size=2, replace=False)
        return archive[a][0] if self.rng.random() < 0.5 else archive[b][0]

    def solve(self, verbose=True, time_limit=None):
        import time
        n, D = self.n_particles, self.dim
        X = self.rng.random((n, D))
        V = self.rng.uniform(-self.vmax, self.vmax, size=(n, D)) * 0.1
        # evaluate
        chroms = [self._decode_to_chromosome(x) for x in X]
        evals = [evaluate_fitness(c, self.p) for c in chroms]
        pbest_X = X.copy()
        pbest_obj = [e[0] for e in evals]
        pbest_flows = [e[1] for e in evals]
        archive = []
        for c, e in zip(chroms, evals):
            archive = self._update_archive(archive, (c, e[0], e[1]))

        start_time = time.time()
        for t in range(self.iters):
            # choose gbest per particle from archive
            gbest_X = []
            for _ in range(n):
                g_chrom = self._select_gbest_from_archive(archive)
                if g_chrom is None:
                    gbest_X.append(self.rng.random(D))
                else:
                    cont = np.zeros(D, dtype=float)
                    u = 0
                    for i, v in enumerate(g_chrom[0:self.nW]): cont[u+i] = float(v)
                    u += self.nW
                    for i, v in enumerate(g_chrom[self.nW:self.nW+self.nC]): cont[u+i] = float(v)
                    u += self.nC
                    for i, v in enumerate(g_chrom[self.nW+self.nC:self.nW+self.nC+self.nP]): cont[u+i] = float(v)
                    u += self.nP
                    cont[u] = (self.H.index(g_chrom[-1]) / float(len(self.H)-1)) if len(self.H) > 1 else 0.0
                    gbest_X.append(cont)
            gbest_X = np.array(gbest_X)

            r1 = self.rng.random((n, D)); r2 = self.rng.random((n, D))
            V = self.chi * ( self.w*V + self.c1*r1*(pbest_X - X) + self.c2*r2*(gbest_X - X) )
            V = np.clip(V, -self.vmax, self.vmax)
            X = np.clip(X + V, 0.0, 1.0)

            chroms = [self._decode_to_chromosome(x) for x in X]
            evals = [evaluate_fitness(c, self.p) for c in chroms]

            for i in range(n):
                cur_obj = evals[i][0]
                old_obj = pbest_obj[i]
                if self._dominates(cur_obj, old_obj):
                    pbest_X[i] = X[i].copy()
                    pbest_obj[i] = cur_obj
                    pbest_flows[i] = evals[i][1]
            for c, e in zip(chroms, evals):
                archive = self._update_archive(archive, (c, e[0], e[1]))

            if verbose and (t % max(1, self.iters//10) == 0):
                print(f"iter {t:4d}  archive_size={len(archive)}")
            if time_limit is not None and (time.time() - start_time) >= float(time_limit):
                if verbose:
                    print(f"Time limit {time_limit}s reached at iteration {t}. Returning current archive.")
                break

        return archive

def find_objective_ranges(params, base_prob, Z1, Z2, Z3):
    """Determine realistic objective ranges for e-constraint method."""
    ranges = {}
    try:
        for name, expr, sense in [("Z2_min", Z2, LpMinimize), ("Z3_max", Z3, LpMaximize)]:
            prob_range = base_prob.copy()
            prob_range.setObjective(expr)
            prob_range.sense = sense
            prob_range.solve()
            if prob_range.status == 1:
                ranges[name] = (value(Z2), value(Z3))
            else: 
                return None
        if "Z2_min" not in ranges or "Z3_max" not in ranges: 
            return None
        z2_min, z3_max = ranges["Z2_min"][0], ranges["Z3_max"][1]
        z2_max, z3_min = ranges["Z3_max"][0], ranges["Z2_min"][1]
        return min(z2_min, z2_max), max(z2_min, z2_max), min(z3_min, z3_max), max(z3_min, z3_max)
    except:
        return None



def solve_with_e_constraint(params, num_steps=3):
    """Complete e-constraint method implementation for web."""
    if not PULP_AVAILABLE:
        return None
    
    try:
        demand_mode = params['demand_mode']
        c_km = params.get('c_km', 0.0)
        co2_dist = params.get('co2_dist', 0.0)

        # Create decision variables
        Yw = LpVariable.dicts("Yw", params['W'], cat='Binary')
        Yc = LpVariable.dicts("Yc", params['C'], cat='Binary') 
        Yp = LpVariable.dicts("Yp", params['P'], cat='Binary')
        Th = LpVariable.dicts("Th", params['H'], cat='Binary')
        # Assignments (routing star approximation)
        Zr = LpVariable.dicts("Zr", [(r, i) for r in params['R'] for i in params['I']], cat='Binary')
        Zc = LpVariable.dicts("Zc", [(c, i) for c in params['C'] for i in params['I']], cat='Binary')
        
        # Create flow variables
        flow_paths = [(a_node, b_node, k) 
                      for a_type, b_type, k_type in [('M','W','K'), ('W','R','K'), ('W','I','K'), ('R','I','K'), ('I','C','K'), ('C','P','K'), ('C','N','K'), ('P','W','K'), ('P','M','K')]
                      for a_node in params[a_type] 
                      for b_node in params[b_type] 
                      for k in params[k_type]]
        X = LpVariable.dicts("X", flow_paths, lowBound=0)
        
        buyback_flow = LpVariable.dicts("buyback_flow", [(h, i, c, k) for h in params['H'] for i in params['I'] for c in params['C'] for k in params['K']], lowBound=0)
        # Per-segment returned amounts and per-product Big-M
        Ret = LpVariable.dicts("Ret", [(h, i, k) for h in params['H'] for i in params['I'] for k in params['K']], lowBound=0)
        M_k = {k: sum(params['D_ik'][(i, k)].b for i in params['I'] if (i, k) in params['D_ik']) for k in params['K']}

        # Consolidated demand per (i,k) and totals per i
        D_ik_mean = {(i, k): params['D_ik'][(i, k)].get_value(demand_mode) if (i, k) in params['D_ik'] else 0.0
                     for i in params['I'] for k in params['K']}
        D_i_total = {i: sum(D_ik_mean[(i, k)] for k in params['K']) for i in params['I']}
        
        # Define objective functions
        fixed_cost = lpSum(params['F_w'][w] * Yw[w] for w in params['W']) + lpSum(params['F_c'][c] * Yc[c] for c in params['C']) + lpSum(params['F_p'][p] * Yp[p] for p in params['P'])
        shipping_cost = lpSum(params['C_ship_k'][k] * params['Dis_ab'][(a,b)] * X[(a,b,k)] for a,b,k in X)
        handling_cost = (lpSum(params['C_rt_k'][k] * X[(i,c,k)] for i in params['I'] for c in params['C'] for k in params['K']) + 
                        lpSum(params['C_rc_k'][k] * X[(c,p,k)] for c in params['C'] for p in params['P'] for k in params['K']) + 
                        lpSum(params['C_dis_k'][k] * X[(c,n,k)] for c in params['C'] for n in params['N'] for k in params['K']) + 
                        lpSum(params['C_rp_k'][k] * X[(p,w,k)] for p in params['P'] for w in params['W'] for k in params['K']) + 
                        lpSum(params['C_de_k'][k] * X[(p,m,k)] for p in params['P'] for m in params['M'] for k in params['K']))
        buyback_cost_expr = lpSum(params['P_h'][h] * buyback_flow[(h,i,c,k)] for h,i,c,k in buyback_flow)
        # Star routing distance for delivery (R->I) and pickup (C->I)
        routing_star_dist = lpSum(2 * params['Dis_ab'][(r, i)] * Zr[(r, i)] for r in params['R'] for i in params['I']) + \
                            lpSum(2 * params['Dis_ab'][(c, i)] * Zc[(c, i)] for c in params['C'] for i in params['I'])

        Z1 = fixed_cost + shipping_cost + handling_cost + buyback_cost_expr + c_km * routing_star_dist
        
        prod_emission = lpSum(params['CO2_p_k'][k] * X[(m,w,k)] for m in params['M'] for w in params['W'] for k in params['K'])
        ship_emission = lpSum(params['CO2_s_k'][k] * params['Dis_ab'][(a,b)] * X[(a,b,k)] for a,b,k in X)
        Z2 = prod_emission + ship_emission - (params['gamma1'] * lpSum(X[(c,p,k)] for c in params['C'] for p in params['P'] for k in params['K'])) - (params['gamma2'] * lpSum(X[(p,w,k)] for p in params['P'] for w in params['W'] for k in params['K'])) + co2_dist * routing_star_dist
        
        Z3 = ((params['lambda3'] * lpSum(X[(c,p,k)] for c in params['C'] for p in params['P'] for k in params['K'])) + 
              (params['lambda4'] * lpSum(X[(p,w,k)] for p in params['P'] for w in params['W'] for k in params['K'])) + 
              lpSum(params['lambda0'] * params['alpha_h'][h] * Th[h] for h in params['H']))

        # Create base problem
        prob = LpProblem("BaseModel", LpMinimize)
        
        # Add constraints
        for i in params['I']:
            for c in params['C']:
                for k in params['K']:
                    prob += X[(i,c,k)] == lpSum(buyback_flow[(h,i,c,k)] for h in params['H'])
                    # Tight per-(i,k) bound
                    demand_fuzzy = params['D_ik'].get((i,k))
                    M_ik = demand_fuzzy.b if demand_fuzzy else 0
                    for h in params['H']:
                        prob += buyback_flow[(h,i,c,k)] <= M_ik * Th[h]
            # Aggregate per-segment returns across collection centers
            for k in params['K']:
                for h in params['H']:
                    prob += Ret[(h,i,k)] == lpSum(buyback_flow[(h,i,c,k)] for c in params['C'])
                prob += lpSum(Ret[(h,i,k)] for h in params['H']) == lpSum(X[(i,c,k)] for c in params['C'])

        # Demand constraints (retailer deliveries, no W->I direct)
        for i in params['I']:
            for k in params['K']:
                prob += lpSum(X[(r, i, k)] for r in params['R']) == D_ik_mean[(i, k)]
        for w in params['W']:
            for i in params['I']:
                for k in params['K']:
                    prob += X[(w, i, k)] == 0

        # Capacity constraints
        for w in params['W']: 
            prob += lpSum(X[(m,w,k)] for m in params['M'] for k in params['K']) + lpSum(X[(p,w,k)] for p in params['P'] for k in params['K']) <= params['Cap_w'][w] * Yw[w]
        for c in params['C']: 
            prob += lpSum(X[(i,c,k)] for i in params['I'] for k in params['K']) <= params['Cap_c'][c] * Yc[c]
        for p in params['P']: 
            prob += lpSum(X[(c,p,k)] for c in params['C'] for k in params['K']) <= params['Cap_p'][p] * Yp[p]
        for r in params['R']: 
            prob += lpSum(X[(w,r,k)] for w in params['W'] for k in params['K']) <= params['Cap_r'][r]
        for m in params['M']: 
            prob += lpSum(X[(m,w,k)] for w in params['W'] for k in params['K']) <= params['Cap_m'][m]
        
        # Flow balance constraints
        for w in params['W']:
            for k in params['K']:
                prob += lpSum(X[(m, w, k)] for m in params['M']) + lpSum(X[(p, w, k)] for p in params['P']) == lpSum(X[(w, r, k)] for r in params['R']) + lpSum(X[(w, i, k)] for i in params['I'])
        for r in params['R']:
            for k in params['K']: 
                prob += lpSum(X[(w, r, k)] for w in params['W']) == lpSum(X[(r, i, k)] for i in params['I'])
        
        # Rate-based constraints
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

        # Exactly one buy-back segment
        prob += lpSum(Th[h] for h in params['H']) == 1

        # Return linkage with price uplift using Big-M
        for i in params['I']:
            for k in params['K']:
                T_ik = lpSum(X[(r,i,k)] for r in params['R']) + lpSum(X[(w,i,k)] for w in params['W'])
                rho_k = params['r_rt_k'][k].get_value(demand_mode)
                beta = params.get('beta', 0.5)
                M_ik = M_k[k]
                for h in params['H']:
                    adj = rho_k + beta * params['alpha_h'][h]
                    prob += Ret[(h,i,k)] <= adj * T_ik + M_ik * (1 - Th[h])
                    prob += Ret[(h,i,k)] >= adj * T_ik - M_ik * (1 - Th[h])

        # Arc gating with open/close decisions
        for k in params['K']:
            Mk = M_k[k]
            for w in params['W']:
                for m in params['M']: prob += X[(m,w,k)] <= Mk * Yw[w]
                for p in params['P']: prob += X[(p,w,k)] <= Mk * Yw[w]
                for i in params['I']: prob += X[(w,i,k)] <= Mk * Yw[w]
            for c in params['C']:
                for i in params['I']: prob += X[(i,c,k)] <= Mk * Yc[c]
                for p in params['P']: prob += X[(c,p,k)] <= Mk * Yp[p]
                for n in params['N']: prob += X[(c,n,k)] <= Mk
            for p in params['P']:
                for m in params['M']: prob += X[(p,m,k)] <= Mk * Yp[p]

        # Unique service assignments and linking to flows
        for i in params['I']:
            prob += lpSum(Zr[(r, i)] for r in params['R']) == 1
            prob += lpSum(Zc[(c, i)] for c in params['C']) == 1
            # Link deliveries to chosen retailer
            prob += lpSum(lpSum(X[(r, i, k)] for k in params['K']) for r in params['R']) == D_i_total[i]
            for r in params['R']:
                prob += lpSum(X[(r, i, k)] for k in params['K']) <= D_i_total[i] * Zr[(r, i)]
            # Link returns to chosen collection center
            M_i = sum(params['D_ik'][(i, k)].b for k in params['K'] if (i, k) in params['D_ik'])
            for c in params['C']:
                prob += lpSum(X[(i, c, k)] for k in params['K']) <= M_i * Zc[(c, i)]
        
        # Find objective ranges
        ranges = find_objective_ranges(params, prob, Z1, Z2, Z3)
        if ranges is None:
            z2_min, z2_max, z3_min, z3_max = 5000, 25000, 100, 1000
        else: 
            z2_min, z2_max, z3_min, z3_max = ranges
        
        # Solve e-constraint problems
        pareto_front = []
        for e2 in np.linspace(z2_min, z2_max, num_steps):
            for e3 in np.linspace(z3_min, z3_max, num_steps):
                prob_e = prob.copy()
                prob_e.setObjective(Z1)
                prob_e += Z2 <= e2, "Epsilon_Constraint_Z2"
                prob_e += Z3 >= e3, "Epsilon_Constraint_Z3"
                prob_e.solve()
                if prob_e.status == 1:
                    z1_val, z2_val, z3_val = value(Z1), value(Z2), value(Z3)
                    # realized star distance for reporting
                    star_km = 0.0
                    for r in params['R']:
                        for i in params['I']:
                            zv = value(Zr[(r, i)])
                            if zv is not None and zv > 0.5:
                                star_km += 2 * params['Dis_ab'][(r, i)]
                    for c in params['C']:
                        for i in params['I']:
                            zv = value(Zc[(c, i)])
                            if zv is not None and zv > 0.5:
                                star_km += 2 * params['Dis_ab'][(c, i)]

                    solution = {
                        'objectives': (z1_val, z2_val, z3_val), 
                        'Yw': {w: Yw[w].varValue for w in params['W']}, 
                        'Yc': {c: Yc[c].varValue for c in params['C']}, 
                        'Yp': {p: Yp[p].varValue for p in params['P']}, 
                        'Th': {h: Th[h].varValue for h in params['H']}, 
                        'Zr': {(r, i): value(Zr[(r, i)]) for r in params['R'] for i in params['I']},
                        'Zc': {(c, i): value(Zc[(c, i)]) for c in params['C'] for i in params['I']},
                        'routing_star_km': star_km,
                        'X': {key: var.varValue for key, var in X.items() if var.varValue and var.varValue > 0.01}
                    }
                    pareto_front.append(solution)
        
        # Remove dominated solutions
        final_pareto = []
        for p1 in pareto_front:
            is_dominated = False
            for p2 in pareto_front:
                if p1 is p2: continue
                p2_obj, p1_obj = p2['objectives'], p1['objectives']
                if (p2_obj[0] <= p1_obj[0] and p2_obj[1] <= p1_obj[1] and p2_obj[2] >= p1_obj[2]) and \
                   (p2_obj[0] < p1_obj[0] or p2_obj[1] < p1_obj[1] or p2_obj[2] > p1_obj[2]):
                    is_dominated = True
                    break
            if not is_dominated: 
                final_pareto.append(p1)
        
        return final_pareto
        
    except Exception as e:
        print(f"e-Constraint method error: {str(e)}")
        return []

# =============================================================================
# --- FLASK APP SETUP ---
# =============================================================================
app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max file size
app.config['UPLOAD_FOLDER'] = 'uploads'
app.secret_key = 'your-secret-key-here'

# Create uploads directory if it doesn't exist
if not os.path.exists(app.config['UPLOAD_FOLDER']):
    os.makedirs(app.config['UPLOAD_FOLDER'])

# =============================================================================
# --- WEB-ADAPTED VISUALIZATION FUNCTIONS ---
# =============================================================================

def create_plotly_3d_graph(solutions, params, method_name):
    """
    Creates a Plotly 3D scatter plot instead of matplotlib for web display.
    """
    if not solutions:
        return None
    
    # Handle different solution formats
    if method_name in ["Genetic Algorithm", "Hybrid GA-SA", "MOPSO"]:
        valid_solutions = [s for s in solutions if s[1][0] != float('inf')]
        if not valid_solutions:
            return None
        costs = [sol[1][0] for sol in valid_solutions]
        emissions = [sol[1][1] for sol in valid_solutions]
        satisfactions = [sol[1][2] for sol in valid_solutions]
    elif method_name == "e-Constraint Method":
        valid_solutions = solutions
        if not valid_solutions:
            return None
        costs = [sol['objectives'][0] for sol in valid_solutions]
        emissions = [sol['objectives'][1] for sol in valid_solutions]
        satisfactions = [sol['objectives'][2] for sol in valid_solutions]
    else:
        return None
    
    # Create 3D scatter plot
    fig = go.Figure(data=[go.Scatter3d(
        x=costs,
        y=emissions,
        z=satisfactions,
        mode='markers',
        marker=dict(
            size=8,
            color=satisfactions,
            colorscale='Viridis',
            showscale=True,
            colorbar=dict(title="Customer Satisfaction"),
            line=dict(width=1, color='black')
        ),
        text=[f'Cost: {c:.2f}<br>Emissions: {e:.2f}<br>Satisfaction: {s:.2f}' 
              for c, e, s in zip(costs, emissions, satisfactions)],
        hovertemplate='<b>Solution</b><br>' +
                      'Cost: %{x:.2f}<br>' +
                      'Emissions: %{y:.2f}<br>' +
                      'Satisfaction: %{z:.2f}<br>' +
                      '<extra></extra>'
    )])
    
    fig.update_layout(
        title=f'3D Pareto Front - {method_name} (Mode: {params.get("demand_mode", "mean")})',
        scene=dict(
            xaxis_title='Z1: Total Cost (Minimize)',
            yaxis_title='Z2: Carbon Emissions (Minimize)',
            zaxis_title='Z3: Customer Satisfaction (Maximize)',
            camera=dict(
                eye=dict(x=1.5, y=1.5, z=1.5)
            )
        ),
        width=800,
        height=600,
        margin=dict(l=0, r=0, b=0, t=50)
    )
    
    return fig.to_json()

def format_solutions_for_web(solutions, params, method_name):
    """
    Formats solutions for web display, filtering out duplicates and limiting to 20 unique solutions.
    """
    if not solutions:
        return []
    
    def solutions_are_similar(sol1_obj, sol2_obj, tolerance=1.0):
        """Check if two solutions have similar objective values within tolerance."""
        # Use relative tolerance for better comparison of large numbers
        rel_tol = 1e-4  # 0.01% relative tolerance
        return (abs(sol1_obj['cost'] - sol2_obj['cost']) < max(tolerance, rel_tol * abs(sol1_obj['cost'])) and
                abs(sol1_obj['emissions'] - sol2_obj['emissions']) < max(tolerance, rel_tol * abs(sol1_obj['emissions'])) and
                abs(sol1_obj['satisfaction'] - sol2_obj['satisfaction']) < max(tolerance, rel_tol * abs(sol1_obj['satisfaction'])))
    
    def facilities_are_different(sol1_fac, sol2_fac):
        """Check if two solutions have different facility configurations."""
        w1 = set(f['id'] for f in sol1_fac['warehouses'])
        w2 = set(f['id'] for f in sol2_fac['warehouses'])
        c1 = set(f['id'] for f in sol1_fac['collection_centers'])
        c2 = set(f['id'] for f in sol2_fac['collection_centers'])
        p1 = set(f['id'] for f in sol1_fac['repair_centers'])
        p2 = set(f['id'] for f in sol2_fac['repair_centers'])
        
        return w1 != w2 or c1 != c2 or p1 != p2
    
    formatted_solutions = []
    seen_solutions = []
    
    def build_routes_for_ga(chrom):
        # Build VRP-like routes for GA/Hybrid using greedy heuristic
        demand_mode = params['demand_mode']
        q_k = params.get('q_k', {k: 1.0 for k in params['K']})
        beta = params.get('beta', 0.5)
        Q = params.get('Q', 999999.0)
        len_yw, len_yc = len(params['W']), len(params['C'])
        open_c = [params['C'][j] for j, g in enumerate(chrom[len_yw:len_yw+len_yc]) if g]
        chosen_h = chrom[-1]

        # Loads
        d_i = {i: 0.0 for i in params['I']}
        p_i = {i: 0.0 for i in params['I']}
        for i in params['I']:
            for k in params['K']:
                dem = params['D_ik'].get((i, k))
                if not dem:
                    continue
                v = dem.get_value(demand_mode)
                qk = q_k.get(k, 1.0)
                d_i[i] += qk * v
                rr = params['r_rt_k'][k].get_value(demand_mode)
                adj = max(0.0, min(1.0, rr + beta * params['alpha_h'][chosen_h]))
                p_i[i] += qk * v * adj

        # Assignments
        r_to_i = {}
        for i in params['I']:
            if d_i[i] > 1e-9:
                r = min(params['R'], key=lambda rn: params['Dis_ab'][(i, rn)])
                r_to_i.setdefault(r, []).append(i)
        c_to_i = {}
        if open_c:
            for i in params['I']:
                if p_i[i] > 1e-9:
                    c = min(open_c, key=lambda cn: params['Dis_ab'][(i, cn)])
                    c_to_i.setdefault(c, []).append(i)

        # Build routes (sequences)
        delivery_routes = _build_greedy_routes(r_to_i, d_i, Q, params['Dis_ab'])
        pickup_routes = _build_greedy_routes(c_to_i, p_i, Q, params['Dis_ab']) if c_to_i else {}

        # Normalize to simple list structure
        def normalize(routes_by_depot):
            out = []
            for depot, routes in routes_by_depot.items():
                for seq in routes:
                    out.append({'depot': depot, 'sequence': seq})
            return out

        return {
            'delivery': normalize(delivery_routes),
            'pickup': normalize(pickup_routes)
        }

    def build_routes_for_econstraint(sol):
        # Build VRP-like routes using Zr/Zc assignments
        demand_mode = params['demand_mode']
        q_k = params.get('q_k', {k: 1.0 for k in params['K']})
        beta = params.get('beta', 0.5)
        Q = params.get('Q', 999999.0)
        # chosen_h
        th_vals = sol.get('Th', {})
        chosen_h = next((h for h, v in th_vals.items() if v and v > 0.5), 0)
        # loads
        d_i = {i: 0.0 for i in params['I']}
        p_i = {i: 0.0 for i in params['I']}
        for i in params['I']:
            for k in params['K']:
                dem = params['D_ik'].get((i, k))
                if not dem:
                    continue
                v = dem.get_value(demand_mode)
                qk = q_k.get(k, 1.0)
                d_i[i] += qk * v
                rr = params['r_rt_k'][k].get_value(demand_mode)
                adj = max(0.0, min(1.0, rr + beta * params['alpha_h'][chosen_h]))
                p_i[i] += qk * v * adj

        # assignments from solution
        Zr = sol.get('Zr', {})
        Zc = sol.get('Zc', {})
        r_to_i, c_to_i = {}, {}
        for (r, i), v in Zr.items():
            if v and v > 0.5 and d_i.get(i, 0) > 1e-9:
                r_to_i.setdefault(r, []).append(i)
        for (c, i), v in Zc.items():
            if v and v > 0.5 and p_i.get(i, 0) > 1e-9:
                c_to_i.setdefault(c, []).append(i)

        delivery_routes = _build_greedy_routes(r_to_i, d_i, Q, params['Dis_ab'])
        pickup_routes = _build_greedy_routes(c_to_i, p_i, Q, params['Dis_ab'])

        def normalize(routes_by_depot):
            out = []
            for depot, routes in routes_by_depot.items():
                for seq in routes:
                    out.append({'depot': depot, 'sequence': seq})
            return out
        return {
            'delivery': normalize(delivery_routes),
            'pickup': normalize(pickup_routes)
        }

    if method_name in ["Genetic Algorithm", "Hybrid GA-SA", "MOPSO"]:
        valid_solutions = [s for s in solutions if s[1][0] != float('inf')]
        sorted_solutions = sorted(valid_solutions, key=lambda x: x[1][0])
        
        for sol in sorted_solutions:
            if len(formatted_solutions) >= 20:  # Limit to 20 solutions
                break
                
            chrom, fitness, flows = sol
            len_yw, len_yc = len(params['W']), len(params['C'])
            
            open_w = sorted([params['W'][j] for j, g in enumerate(chrom[0:len_yw]) if g])
            open_c = sorted([params['C'][j] for j, g in enumerate(chrom[len_yw:len_yw+len_yc]) if g])
            open_p = sorted([params['P'][j] for j, g in enumerate(chrom[len_yw+len_yc:-1]) if g])
            chosen_h = chrom[-1]
            
            current_objectives = {
                'cost': fitness[0],
                'emissions': fitness[1],
                'satisfaction': fitness[2]
            }
            
            current_facilities = {
                'warehouses': [{'id': w, 'location': params['all_locations'][w]} for w in open_w],
                'collection_centers': [{'id': c, 'location': params['all_locations'][c]} for c in open_c],
                'repair_centers': [{'id': p, 'location': params['all_locations'][p]} for p in open_p]
            }
            
            # Check if this solution is unique (different objectives OR different facilities)
            is_unique = True
            for seen_sol in seen_solutions:
                if (solutions_are_similar(current_objectives, seen_sol['objectives']) and
                    not facilities_are_different(current_facilities, seen_sol['facilities'])):
                    is_unique = False
                    break
            
            if is_unique:
                # Build VRP-like routes for map visualization
                routes = build_routes_for_ga(chrom)
                solution_data = {
                    'id': len(formatted_solutions) + 1,
                    'objectives': current_objectives,
                    'facilities': current_facilities,
                    'pricing_strategy': {
                        'segment': chosen_h,
                        'price': params['P_h'][chosen_h]
                    },
                    'routes': routes,
                    'flows': [{'from': path[0], 'to': path[1], 'product': path[2], 'quantity': value} 
                             for path, value in flows.items() if value > 0.01]
                }
                formatted_solutions.append(solution_data)
                seen_solutions.append(solution_data)
    
    elif method_name == "e-Constraint Method":
        sorted_solutions = sorted(solutions, key=lambda x: x['objectives'][0])
        
        for sol in sorted_solutions:
            if len(formatted_solutions) >= 20:  # Limit to 20 solutions
                break
                
            open_w = sorted([w for w, val in sol['Yw'].items() if val > 0.5])
            open_c = sorted([c for c, val in sol['Yc'].items() if val > 0.5])
            open_p = sorted([p for p, val in sol['Yp'].items() if val > 0.5])
            chosen_h = [h for h, val in sol['Th'].items() if val > 0.5][0]
            
            current_objectives = {
                'cost': sol['objectives'][0],
                'emissions': sol['objectives'][1],
                'satisfaction': sol['objectives'][2]
            }
            
            current_facilities = {
                'warehouses': [{'id': w, 'location': params['all_locations'][w]} for w in open_w],
                'collection_centers': [{'id': c, 'location': params['all_locations'][c]} for c in open_c],
                'repair_centers': [{'id': p, 'location': params['all_locations'][p]} for p in open_p]
            }
            
            # Check if this solution is unique
            is_unique = True
            for seen_sol in seen_solutions:
                if (solutions_are_similar(current_objectives, seen_sol['objectives']) and
                    not facilities_are_different(current_facilities, seen_sol['facilities'])):
                    is_unique = False
                    break
            
            if is_unique:
                routes = build_routes_for_econstraint(sol)
                solution_data = {
                    'id': len(formatted_solutions) + 1,
                    'objectives': current_objectives,
                    'facilities': current_facilities,
                    'pricing_strategy': {
                        'segment': chosen_h,
                        'price': params['P_h'][chosen_h]
                    },
                    'routes': routes,
                    'flows': [{'from': path[0], 'to': path[1], 'product': path[2], 'quantity': value} 
                             for path, value in sol['X'].items() if value > 0.01]
                }
                formatted_solutions.append(solution_data)
                seen_solutions.append(solution_data)
    
    print(f"Filtered {len(solutions)} solutions down to {len(formatted_solutions)} unique solutions")
    return formatted_solutions

# =============================================================================
# --- ROUTES ---
# =============================================================================

@app.route('/')
def index():
    """Main page with file upload interface."""
    return render_template('index.html')

@app.route('/upload', methods=['POST'])
def upload_file():
    """Handle file upload and return file info."""
    if 'file' not in request.files:
        return jsonify({'error': 'No file selected'}), 400
    
    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'No file selected'}), 400
    
    if file and file.filename.endswith('.xlsx'):
        # Clean up any existing temp files first
        upload_dir = app.config['UPLOAD_FOLDER']
        for existing_file in os.listdir(upload_dir):
            if existing_file.startswith('temp_') and existing_file.endswith('.xlsx'):
                try:
                    os.remove(os.path.join(upload_dir, existing_file))
                    print(f"Cleaned up old temp file: {existing_file}")
                except OSError:
                    pass  # File might be in use, skip
        
        # Save new file
        filename = f"temp_{random.randint(1000, 9999)}_{file.filename}"
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(filepath)
        
        try:
            # Validate file structure
            required_sheets = ['Locations', 'Demand', 'Capacity', 'Fixed_Setup_Cost', 
                             'Cost', 'Rates', 'Emission']
            xl_file = pd.ExcelFile(filepath)
            missing_sheets = [sheet for sheet in required_sheets if sheet not in xl_file.sheet_names]
            
            if missing_sheets:
                os.remove(filepath)
                return jsonify({'error': f'Missing required sheets: {", ".join(missing_sheets)}'}), 400
            
            # Extract location data for map visualization
            locations_df = pd.read_excel(filepath, sheet_name='Locations')
            locations_data = []
            for _, row in locations_df.iterrows():
                locations_data.append({
                    'id': row['LocationID'],
                    'type': row['Type'],
                    'lat': float(row['Latitude']),
                    'lng': float(row['Longitude'])
                })
            
            return jsonify({
                'success': True, 
                'filename': filename, 
                'filepath': filepath,
                'locations': locations_data
            })
        
        except Exception as e:
            if os.path.exists(filepath):
                os.remove(filepath)
            return jsonify({'error': f'Invalid Excel file: {str(e)}'}), 400
    
    return jsonify({'error': 'Please upload an Excel (.xlsx) file'}), 400

@app.route('/optimize', methods=['POST'])
def optimize():
    """Run optimization with selected parameters."""
    try:
        data = request.get_json()
        filepath = data.get('filepath')
        demand_mode = data.get('demand_mode', 'mean')
        method = int(data.get('method', 1))
        time_limit = data.get('time_limit', 120)  # Default 2 minutes
        time_limit = max(30, min(600, int(time_limit)))  # Clamp between 30s and 10 minutes
        
        if not filepath or not os.path.exists(filepath):
            return jsonify({'error': 'File not found'}), 400
        
        # Load data
        data_manager = DataManager(filepath)
        params = data_manager.load_all_data(demand_mode=demand_mode)
        
        # Run optimization based on method
        solutions = None
        method_name = ""
        
        if method == 1:
            method_name = "Genetic Algorithm"
            print(f"Starting GA with {time_limit}s time limit...")
            solver = GeneticAlgorithm(params, pop_size=200, generations=200, mutation_rate=0.15, time_limit=time_limit)
            solutions = solver.run()
        elif method == 2:
            method_name = "Hybrid GA-SA"
            print(f"Starting Hybrid GA-SA with {time_limit}s time limit...")
            solver = HybridGASA(params, pop_size=200, generations=200, time_limit=time_limit)
            solutions = solver.run()
        elif method == 3:
            method_name = "e-Constraint Method"
            if not PULP_AVAILABLE:
                return jsonify({'error': 'PuLP library not available for e-Constraint method'}), 400
            solutions = solve_with_e_constraint(params, num_steps=3)  # Reduced for web
            print(f"e-Constraint returned {len(solutions) if solutions else 0} solutions")
        elif method == 4:
            # Embedded Multi-Objective PSO path (returns GA-format solutions)
            method_name = "MOPSO"
            print(f"Starting MOPSO with time budget ~{time_limit}s...")
            mopso = MOPSO(params, n_particles=120, iters=1000000, seed=42)
            solutions = mopso.solve(verbose=True, time_limit=time_limit)
        
        if not solutions:
            if method == 3:
                return jsonify({'error': 'e-Constraint method found no feasible solutions. Try reducing the number of steps or check data constraints.'}), 400
            else:
                return jsonify({'error': 'No solutions found'}), 400
        
        # Format results for web
        formatted_solutions = format_solutions_for_web(solutions, params, method_name)
        plot_json = create_plotly_3d_graph(solutions, params, method_name)
        
        # Keep file for subsequent runs - don't delete it
        
        return jsonify({
            'success': True,
            'method': method_name,
            'demand_mode': demand_mode,
            'solutions': formatted_solutions,
            'plot': plot_json,
            'summary': {
                'total_solutions': len(formatted_solutions),
                'best_cost': min(sol['objectives']['cost'] for sol in formatted_solutions) if formatted_solutions else 0,
                'best_emissions': min(sol['objectives']['emissions'] for sol in formatted_solutions) if formatted_solutions else 0,
                'best_satisfaction': max(sol['objectives']['satisfaction'] for sol in formatted_solutions) if formatted_solutions else 0
            }
        })
    
    except Exception as e:
        # Clean up file on error
        filepath = data.get('filepath') if 'data' in locals() else None
        if filepath and os.path.exists(filepath):
            os.remove(filepath)
        
        return jsonify({'error': f'Optimization failed: {str(e)}'}), 500

@app.route('/sensitivity', methods=['POST'])
def sensitivity_analysis():
    """Run sensitivity analysis for a specific parameter."""
    try:
        data = request.get_json()
        filepath = data.get('filepath')
        demand_mode = data.get('demand_mode', 'mean')
        method = int(data.get('method', 1))
        time_limit = data.get('time_limit', 120)
        parameter = data.get('parameter')
        percentage_change = float(data.get('percentage_change', 0))
        
        if not filepath or not os.path.exists(filepath):
            return jsonify({'error': 'File not found'}), 400
        
        if not parameter:
            return jsonify({'error': 'Parameter not specified'}), 400
        
        # Load base data
        data_manager = DataManager(filepath)
        base_params = data_manager.load_all_data(demand_mode=demand_mode)
        
        # Run sensitivity analysis (10 steps from 0% to target percentage)
        steps = 10
        results = []
        
        for i in range(steps + 1):  # 0% to target%
            current_percentage = (percentage_change * i) / steps
            
            # Create modified parameters
            modified_params = modify_parameter(base_params.copy(), parameter, current_percentage)
            
            # Run optimization
            if method == 1:
                solver = GeneticAlgorithm(modified_params, pop_size=100, generations=100, time_limit=time_limit//steps)
                solutions = solver.run()
            elif method == 2:
                solver = HybridGASA(modified_params, pop_size=100, generations=100, time_limit=time_limit//steps)
                solutions = solver.run()
            elif method == 3:
                if not PULP_AVAILABLE:
                    return jsonify({'error': 'PuLP library not available for e-Constraint method'}), 400
                solutions = solve_with_e_constraint(modified_params, num_steps=2)
            
            # Extract best objectives
            if solutions:
                if method in [1, 2]:  # GA/Hybrid
                    valid_solutions = [s for s in solutions if s[1][0] != float('inf')]
                    if valid_solutions:
                        best_cost = min(s[1][0] for s in valid_solutions)
                        best_emissions = min(s[1][1] for s in valid_solutions)
                        best_satisfaction = max(s[1][2] for s in valid_solutions)
                    else:
                        best_cost = best_emissions = best_satisfaction = None
                else:  # e-Constraint
                    best_cost = min(s['objectives'][0] for s in solutions)
                    best_emissions = min(s['objectives'][1] for s in solutions)
                    best_satisfaction = max(s['objectives'][2] for s in solutions)
            else:
                best_cost = best_emissions = best_satisfaction = None
            
            results.append({
                'percentage': current_percentage,
                'best_cost': best_cost,
                'best_emissions': best_emissions,
                'best_satisfaction': best_satisfaction
            })
        
        # Keep file for subsequent runs - don't delete it
        
        return jsonify({
            'success': True,
            'parameter': parameter,
            'target_percentage': percentage_change,
            'results': results
        })
    
    except Exception as e:
        # Clean up file on error
        filepath = data.get('filepath') if 'data' in locals() else None
        if filepath and os.path.exists(filepath):
            os.remove(filepath)
        
        return jsonify({'error': f'Sensitivity analysis failed: {str(e)}'}), 500

def modify_parameter(params, parameter, percentage):
    """Modify a specific parameter by the given percentage."""
    multiplier = 1 + (percentage / 100)
    
    if parameter == 'F_w':
        for key in params['F_w']:
            params['F_w'][key] *= multiplier
    elif parameter == 'F_c':
        for key in params['F_c']:
            params['F_c'][key] *= multiplier
    elif parameter == 'F_p':
        for key in params['F_p']:
            params['F_p'][key] *= multiplier
    elif parameter == 'C_ship_k':
        for key in params['C_ship_k']:
            params['C_ship_k'][key] *= multiplier
    elif parameter == 'C_rt_k':
        for key in params['C_rt_k']:
            params['C_rt_k'][key] *= multiplier
    elif parameter == 'C_rc_k':
        for key in params['C_rc_k']:
            params['C_rc_k'][key] *= multiplier
    elif parameter == 'C_dis_k':
        for key in params['C_dis_k']:
            params['C_dis_k'][key] *= multiplier
    elif parameter == 'C_rp_k':
        for key in params['C_rp_k']:
            params['C_rp_k'][key] *= multiplier
    elif parameter == 'C_de_k':
        for key in params['C_de_k']:
            params['C_de_k'][key] *= multiplier
    elif parameter == 'P_h':
        for key in params['P_h']:
            params['P_h'][key] *= multiplier
        # Recalculate alpha_h with new prices
        params['alpha_h'] = {h: 1 - np.exp(-0.1 * p) for h, p in params['P_h'].items()}
    elif parameter == 'gamma1':
        params['gamma1'] *= multiplier
    elif parameter == 'gamma2':
        params['gamma2'] *= multiplier
    elif parameter == 'lambda3':
        params['lambda3'] *= multiplier
    elif parameter == 'lambda4':
        params['lambda4'] *= multiplier
    elif parameter == 'lambda0':
        params['lambda0'] *= multiplier
    elif parameter == 'return_rate_multiplier':
        # This will modify the 0.5 multiplier in evaluate_fitness
        params['return_rate_multiplier'] = 0.5 * multiplier
    
    return params

@app.route('/parameter-values', methods=['POST'])
def get_parameter_values():
    """Get current values of a parameter for preview."""
    try:
        data = request.get_json()
        filepath = data.get('filepath')
        demand_mode = data.get('demand_mode', 'mean')
        parameter = data.get('parameter')
        
        if not filepath or not os.path.exists(filepath):
            return jsonify({'error': 'File not found'}), 400
        
        # Load data
        data_manager = DataManager(filepath)
        params = data_manager.load_all_data(demand_mode=demand_mode)
        
        # Get parameter values
        values = []
        if parameter in ['F_w', 'F_c', 'F_p']:
            values = list(params[parameter].values())
        elif parameter in ['C_ship_k', 'C_rt_k', 'C_rc_k', 'C_dis_k', 'C_rp_k', 'C_de_k']:
            values = list(params[parameter].values())
        elif parameter == 'P_h':
            values = list(params['P_h'].values())
        elif parameter in ['gamma1', 'gamma2', 'lambda3', 'lambda4', 'lambda0']:
            values = [params[parameter]]
        elif parameter == 'return_rate_multiplier':
            # Reflect current beta used in evaluate_fitness
            values = [params.get('beta', 0.5)]
        
        return jsonify({
            'success': True,
            'parameter': parameter,
            'values': values[:3]  # Only first 3 values
        })
    
    except Exception as e:
        return jsonify({'error': f'Failed to get parameter values: {str(e)}'}), 500

@app.route('/results')
def results():
    """Results display page."""
    return render_template('results.html')

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)