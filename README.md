# Closed-loop Supply Chain Optimizer - Web Interface

A web-based interface for optimizing closed-loop supply chain networks using fuzzy logic and multi-objective optimization algorithms.

## Features

- **Web-based Interface**: Easy-to-use HTML interface with drag-and-drop file upload
- **Multiple Optimization Methods**: 
  - Genetic Algorithm (NSGA-II) - Fast heuristic approach
  - Hybrid GA + Simulated Annealing - Better quality solutions
  - e-Constraint Method - Exact solutions (requires PuLP)
- **Fuzzy Logic Support**: Handles uncertain demand and rates using triangular fuzzy numbers
- **Interactive 3D Visualization**: Web-compatible 3D Pareto front using Plotly
- **Demand Processing Modes**: Min, Mean, Max defuzzification options
- **Detailed Results**: Facility locations, material flows, and objective values

## Requirements

- Python 3.7+
- Required packages (install via `pip install -r requirements.txt`):
  - Flask
  - pandas
  - numpy
  - plotly
  - haversine
  - openpyxl
  - pulp (optional, for e-Constraint method)

## Installation & Setup

1. **Clone or download** this repository
2. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```
3. **Run the application**:
   ```bash
   python app.py
   ```
4. **Open your browser** and go to: http://localhost:5000

## Usage

### 1. Prepare Your Data File

Create an Excel (.xlsx) file with the following sheets:

- **Locations**: LocationID, Type, Latitude, Longitude
- **Demand**: CustomerID, ProductID, Demand (as fuzzy numbers like "(100,120,150)")
- **Capacity**: Location Type, ID, Capacity
- **Fixed_Setup_Cost**: Facility Type, ID, Fixed Setup Cost
- **Cost**: Product, c_ship, c_rt, c_rc, c_dis, c_rp, c_de
- **Rates**: Product Type (k), Return Rate (r_rt), Recycle Rate (r_rc), etc.
- **Emission**: Product Type (k), Emission per Unit Production, Emission per Unit Shipping

### 2. Use the Web Interface

1. **Upload your Excel file** using the drag-and-drop area
2. **Select demand processing mode**:
   - **Min**: Uses minimum values from fuzzy numbers (conservative)
   - **Mean**: Uses average values (balanced)
   - **Max**: Uses maximum values (optimistic)
3. **Choose optimization method**:
   - **Genetic Algorithm**: Fast, good for quick analysis
   - **Hybrid GA-SA**: Slower but higher quality solutions
   - **e-Constraint**: Exact method (very slow, requires PuLP)
4. **Click "Run Optimization"** and wait for results

### 3. Analyze Results

The interface will display:

- **Summary cards** with best objective values
- **Interactive 3D plot** of the Pareto front
- **Solution table** with detailed results
- **Solution details** (click "Details" for each solution)

## File Structure

```
├── app.py                 # Main Flask application
├── requirements.txt       # Python dependencies
├── templates/
│   └── index.html        # Main web interface
├── static/
│   ├── css/
│   │   └── style.css     # Custom styling
│   └── js/
│       └── app.js        # Frontend JavaScript
├── uploads/              # Temporary file storage
└── README.md            # This file
```

## Technical Details

### Optimization Algorithms

1. **NSGA-II Genetic Algorithm**: Multi-objective evolutionary algorithm
2. **Simulated Annealing**: Local search refinement method
3. **e-Constraint**: Exact method converting multi-objective to single-objective

### Objectives

- **Z1 (Cost)**: Minimize total cost (fixed + shipping + handling + buyback)
- **Z2 (Emissions)**: Minimize carbon emissions (production + shipping - savings)
- **Z3 (Satisfaction)**: Maximize customer satisfaction from returns

### 3D Visualization

The web interface uses **Plotly.js** for interactive 3D visualization, which provides:
- Rotation and zoom capabilities
- Hover information for each solution point
- Color-coded points based on satisfaction levels
- Export options for plots

## Troubleshooting

### Common Issues

1. **File Upload Errors**:
   - Ensure your Excel file has all required sheets
   - Check that fuzzy numbers are formatted correctly: "(min,most_likely,max)"
   - File size limit is 16MB

2. **Optimization Errors**:
   - Verify data consistency (capacities, demands, etc.)
   - Try with a smaller dataset first
   - Check that all location coordinates are valid

3. **Performance Issues**:
   - Reduce population size for faster results
   - Use Genetic Algorithm instead of Hybrid method
   - Consider smaller datasets for testing

### Browser Compatibility

- Modern browsers (Chrome, Firefox, Safari, Edge)
- JavaScript must be enabled
- WebGL support recommended for 3D plots

## Example Data Format

**Demand Sheet Example**:
```
CustomerID | ProductID | Demand
I1         | K1        | (100,120,150)
I1         | K2        | (80,100,120)
I2         | K1        | (150,200,250)
```

**Locations Sheet Example**:
```
LocationID | Type | Latitude | Longitude
M1         | M    | 40.7128  | -74.0060
W1         | W    | 41.8781  | -87.6298
R1         | R    | 34.0522  | -118.2437
```

## License

This project is for academic and research purposes. Please cite appropriately if used in publications.

## Support

For issues or questions:
1. Check the troubleshooting section above
2. Verify your data format matches the examples
3. Test with the provided sample data file