// =============================================================================
// SUPPLY CHAIN OPTIMIZER - FRONTEND APPLICATION
// =============================================================================

class SupplyChainOptimizer {
    constructor() {
        this.currentFilePath = null;
        this.currentResults = null;
        this.countdownTimer = null;
        this.optimizationStartTime = null;
        this.networkMap = null;
        this.locationData = null;
        this.currentSolutionIndex = null;
        this.currentParameters = null;
        this.sensitivityRunning = false;
        // Node type and cluster color maps
        this.nodeTypeMap = {};
        this.retailerClusterColors = {};
        this.collectionClusterColors = {};
        this.initializeEventListeners();
    }

    initializeEventListeners() {
        // File upload handling
        const fileInput = document.getElementById('fileInput');
        const fileUploadArea = document.getElementById('fileUploadArea');
        const runButton = document.getElementById('runOptimization');

        // File input change
        fileInput.addEventListener('change', (e) => this.handleFileSelect(e));

        // Drag and drop functionality
        fileUploadArea.addEventListener('click', () => fileInput.click());
        fileUploadArea.addEventListener('dragover', (e) => this.handleDragOver(e));
        fileUploadArea.addEventListener('dragleave', (e) => this.handleDragLeave(e));
        fileUploadArea.addEventListener('drop', (e) => this.handleFileDrop(e));

        // Run optimization button
        runButton.addEventListener('click', () => this.runOptimization());
        
        // Sensitivity analysis button
        const sensitivityButton = document.getElementById('sensitivityAnalysis');
        sensitivityButton.addEventListener('click', () => this.showSensitivityAnalysis());
        
        // Algorithm selection change - show/hide time limit
        const algorithmSelect = document.getElementById('algorithmSelect');
        algorithmSelect.addEventListener('change', () => this.handleAlgorithmChange());
        
        // Sensitivity analysis parameter selection
        const sensitivityParameter = document.getElementById('sensitivityParameter');
        sensitivityParameter.addEventListener('change', () => this.handleParameterChange());
        
        // Sensitivity analysis slider
        const sensitivitySlider = document.getElementById('sensitivitySlider');
        sensitivitySlider.addEventListener('input', () => this.handleSliderChange());
        
        // Run sensitivity analysis button
        const runSensitivityButton = document.getElementById('runSensitivityAnalysis');
        runSensitivityButton.addEventListener('click', () => this.runSensitivityAnalysis());
        
        // Exit sensitivity analysis button
        const exitSensitivityButton = document.getElementById('exitSensitivityAnalysis');
        exitSensitivityButton.addEventListener('click', () => this.exitSensitivityAnalysis());
        
        // Initialize algorithm change handler
        this.handleAlgorithmChange();

        // Initialize Bootstrap tooltips
        this.initializeTooltips();
    }

    initializeTooltips() {
        const tooltipTriggerList = [].slice.call(document.querySelectorAll('[data-bs-toggle="tooltip"]'));
        tooltipTriggerList.map(tooltipTriggerEl => new bootstrap.Tooltip(tooltipTriggerEl));
    }

    handleAlgorithmChange() {
        const algorithmSelect = document.getElementById('algorithmSelect');
        const timeLimitSection = document.getElementById('timeLimitSection');
        
        // Show time limit only for heuristic algorithms (GA, Hybrid, MOPSO)
        if (algorithmSelect.value === '1' || algorithmSelect.value === '2' || algorithmSelect.value === '4') {
            timeLimitSection.style.display = 'block';
        } else {
            timeLimitSection.style.display = 'none';
        }
    }

    startCountdownTimer(timeLimit) {
        this.optimizationStartTime = Date.now();
        const timerDisplay = document.getElementById('timerDisplay');
        const timerText = document.getElementById('timerText');
        const timerProgress = document.getElementById('timerProgress');
        
        // Show timer
        timerDisplay.style.display = 'block';
        
        this.countdownTimer = setInterval(() => {
            const elapsed = Math.floor((Date.now() - this.optimizationStartTime) / 1000);
            const remaining = Math.max(0, timeLimit - elapsed);
            const progressPercent = Math.max(0, (remaining / timeLimit) * 100);
            
            // Update display
            const minutes = Math.floor(remaining / 60);
            const seconds = remaining % 60;
            timerText.textContent = `Time remaining: ${minutes}:${seconds.toString().padStart(2, '0')}`;
            timerProgress.style.width = `${progressPercent}%`;
            
            // Change color when time is running low
            if (progressPercent < 20) {
                timerProgress.className = 'progress-bar progress-bar-striped progress-bar-animated bg-danger';
            } else if (progressPercent < 50) {
                timerProgress.className = 'progress-bar progress-bar-striped progress-bar-animated bg-warning';
            }
            
            // Stop when time is up
            if (remaining <= 0) {
                this.stopCountdownTimer();
                timerText.textContent = 'Time limit reached - finishing current generation...';
            }
        }, 1000);
    }

    stopCountdownTimer() {
        if (this.countdownTimer) {
            clearInterval(this.countdownTimer);
            this.countdownTimer = null;
        }
        
        // Hide timer after a short delay
        setTimeout(() => {
            const timerDisplay = document.getElementById('timerDisplay');
            if (timerDisplay) {
                timerDisplay.style.display = 'none';
            }
        }, 2000);
    }

    initializeNetworkMap() {
        if (!this.locationData || this.locationData.length === 0) return;
        if (this.networkMap) return; // Already initialized

        console.log('🗺️ Initializing network map...');

        // Show the map section
        document.getElementById('networkMapSection').style.display = 'block';

        // Calculate center of all locations
        const lats = this.locationData.map(loc => loc.lat);
        const lngs = this.locationData.map(loc => loc.lng);
        const centerLat = (Math.min(...lats) + Math.max(...lats)) / 2;
        const centerLng = (Math.min(...lngs) + Math.max(...lngs)) / 2;

        // Initialize Leaflet map with optimized settings
        this.networkMap = L.map('networkMap', {
            zoomControl: true,
            preferCanvas: true, // Better performance for many markers
            renderer: L.canvas() // Use canvas for better performance
        }).setView([centerLat, centerLng], 6);

        // Add tile layer with faster loading
        L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
            attribution: '© OpenStreetMap contributors',
            maxZoom: 18,
            crossOrigin: true
        }).addTo(this.networkMap);

        // Add location markers efficiently
        this.addLocationMarkers();
        
        console.log(`✅ Map initialized with ${this.locationData.length} locations`);
    }

    addLocationMarkers() {
        if (!this.networkMap || !this.locationData) return;

        // Define colors and icons for each echelon type
        const echelonStyles = {
            'M': { color: '#ff6b6b', icon: '🏭', name: 'Manufacturer' },
            'W': { color: '#4ecdc4', icon: '🏪', name: 'Warehouse' },
            'R': { color: '#45b7d1', icon: '🏬', name: 'Retailer' },
            'I': { color: '#96ceb4', icon: '👥', name: 'Customer' },
            'C': { color: '#feca57', icon: '♻️', name: 'Collection Center' },
            'P': { color: '#ff9ff3', icon: '🔧', name: 'Repair Center' },
            'N': { color: '#54a0ff', icon: '🗑️', name: 'Disposal' }
        };

        this.locationData.forEach(location => {
            const t = this.normalizeType(location.type);
            const style = echelonStyles[t] || { color: '#666', icon: '📍', name: 'Unknown' };
            
            // Create custom icon
            const customIcon = L.divIcon({
                html: `<div style="background-color: ${style.color}; color: white; border-radius: 50%; width: 30px; height: 30px; display: flex; align-items: center; justify-content: center; font-size: 16px; border: 2px solid white; box-shadow: 0 2px 4px rgba(0,0,0,0.3);">${style.icon}</div>`,
                className: 'custom-marker',
                iconSize: [30, 30],
                iconAnchor: [15, 15]
            });

            // Add marker
            const marker = L.marker([location.lat, location.lng], { icon: customIcon })
                .bindPopup(`
                    <div style="text-align: center;">
                        <h6><strong>${style.icon} ${location.id}</strong></h6>
                        <p><em>${style.name}</em></p>
                        <small>Lat: ${location.lat.toFixed(4)}<br>Lng: ${location.lng.toFixed(4)}</small>
                    </div>
                `)
                .addTo(this.networkMap);
        });
    }

    showSolutionOnMap(solutionIndex) {
        console.log(`🗺️ Showing solution ${solutionIndex + 1} on map`);
        
        // Initialize map if not already done
        if (!this.networkMap) {
            this.initializeNetworkMap();
        }
        
        if (!this.currentResults || !this.currentResults.solutions[solutionIndex]) {
            console.error('❌ No solution data found for index:', solutionIndex);
            return;
        }

        // Clear existing connections
        this.clearMapConnections();

        const solution = this.currentResults.solutions[solutionIndex];
        this.currentSolutionIndex = solutionIndex;
        
        console.log(`📊 Solution has ${solution.flows ? solution.flows.length : 0} flows`);

        // Draw connections based on flows
        this.drawSolutionConnections(solution);

        // Highlight active facilities
        this.highlightActiveFacilities(solution);

        // Update map title
        const mapSection = document.querySelector('#networkMapSection h5');
        if (mapSection) {
            mapSection.innerHTML = `
                <i class="fas fa-map-marked-alt me-2"></i>
                Supply Chain Network Map - Solution #${solutionIndex + 1}
            `;
        }
    }

    clearMapConnections() {
        if (!this.networkMap) return;

        console.log('🧹 Clearing existing map connections');

        // Store layers to remove (to avoid modifying collection while iterating)
        const layersToRemove = [];
        this.networkMap.eachLayer(layer => {
            if (layer instanceof L.Polyline && !(layer instanceof L.Marker)) {
                layersToRemove.push(layer);
            }
        });

        // Remove the layers
        layersToRemove.forEach(layer => {
            this.networkMap.removeLayer(layer);
        });

        console.log(`🗑️ Removed ${layersToRemove.length} connection lines`);
    }

    drawSolutionConnections(solution) {
        // Prefer VRP routes if present in solution
        if (solution.routes && (solution.routes.delivery?.length || solution.routes.pickup?.length)) {
            console.log('🚚 Drawing VRP routes');
            // Ensure cluster colors are ready
            this.assignClusterColorsFromRoutes(solution.routes);

            let drawn = 0;
            const drawRoute = (route, type) => {
                const seq = route.sequence;
                for (let i = 0; i < seq.length - 1; i++) {
                    const fromId = seq[i];
                    const toId = seq[i + 1];
                    const fromLoc = this.locationData.find(l => l.id === fromId);
                    const toLoc = this.locationData.find(l => l.id === toId);
                    if (!fromLoc || !toLoc) continue;
                    const color = type === 'delivery' ? (this.retailerClusterColors[route.depot] || '#2c3e50')
                                                      : (this.collectionClusterColors[route.depot] || '#16a085');
                    const dashArray = type === 'delivery' ? null : '2, 6';
                    const polyline = L.polyline([
                        [fromLoc.lat, fromLoc.lng],
                        [toLoc.lat, toLoc.lng]
                    ], {
                        color,
                        weight: 4,
                        opacity: 0.9,
                        dashArray
                    });
                    polyline.addTo(this.networkMap);
                    drawn++;
                }
            };

            (solution.routes.delivery || []).forEach(r => drawRoute(r, 'delivery'));
            (solution.routes.pickup || []).forEach(r => drawRoute(r, 'pickup'));
            console.log(`✅ Drew ${drawn} VRP route segments`);
            return;
        }

        // Fallback to direct arcs if no VRP routes provided
        if (!solution.flows || solution.flows.length === 0) {
            console.log('⚠️ No flows found in solution');
            return;
        }
        console.log(`🔗 Drawing ${solution.flows.length} flows (fallback)`);
        this.assignClusterColors({ flows: solution.flows });
        const connections = {};
        solution.flows.forEach(flow => {
            const key = `${flow.from}-${flow.to}`;
            if (!connections[key]) connections[key] = { from: flow.from, to: flow.to, totalFlow: 0 };
            connections[key].totalFlow += flow.quantity;
        });
        const maxFlow = Math.max(...Object.values(connections).map(c => c.totalFlow));
        Object.values(connections).forEach(cn => {
            const fromLoc = this.locationData.find(loc => loc.id === cn.from);
            const toLoc = this.locationData.find(loc => loc.id === cn.to);
            if (!fromLoc || !toLoc) return;
            const intensity = cn.totalFlow / maxFlow;
            const fromType = this.getNodeType(cn.from);
            const toType = this.getNodeType(cn.to);
            let color = this.getFlowColor(intensity);
            let dashArray = '5, 5';
            if (fromType === 'R' && toType === 'I') { color = this.retailerClusterColors[cn.from] || color; dashArray = null; }
            if (fromType === 'I' && toType === 'C') { color = this.collectionClusterColors[cn.to] || color; dashArray = '2, 6'; }
            L.polyline([[fromLoc.lat, fromLoc.lng], [toLoc.lat, toLoc.lng]], { color, weight: 4, opacity: 0.85, dashArray }).addTo(this.networkMap);
        });
    }

    getFlowColor(intensity) {
        // Color gradient from light blue to red based on flow intensity
        if (intensity < 0.3) return '#3498db';      // Light blue for low flow
        else if (intensity < 0.6) return '#f39c12'; // Orange for medium flow
        else return '#e74c3c';                       // Red for high flow
    }

    highlightActiveFacilities(solution) {
        // This could be enhanced to highlight active facilities differently
        // For now, the connections themselves show which facilities are active
    }

    // Build lookup map for node types from uploaded locations
    buildNodeTypeMap() {
        this.nodeTypeMap = {};
        if (!this.locationData) return;
        this.locationData.forEach(loc => {
            this.nodeTypeMap[loc.id] = this.normalizeType(loc.type);
        });
    }

    getNodeType(nodeId) {
        return this.nodeTypeMap[nodeId];
    }

    normalizeType(t) {
        if (!t) return t;
        const s = String(t).trim();
        const upper = s.toUpperCase();
        // Already a code
        if (['M','W','R','I','C','P','N'].includes(upper)) return upper;
        // Map common names to codes
        const map = {
            'MANUFACTURER': 'M',
            'WAREHOUSE': 'W',
            'RETAILER': 'R',
            'CUSTOMER': 'I',
            'COLLECTION': 'C',
            'COLLECTION CENTER': 'C',
            'REPAIR': 'P',
            'REPAIR CENTER': 'P',
            'DISPOSAL': 'N',
            'LANDFILL': 'N'
        };
        return map[upper] || s.charAt(0).toUpperCase();
    }

    // Assign distinct colors per cluster (retailer for deliveries, collection for pickups)
    assignClusterColors(solution) {
        const retailerSet = new Set();
        const collectionSet = new Set();
        (solution.flows || []).forEach(flow => {
            const fromType = this.getNodeType(flow.from);
            const toType = this.getNodeType(flow.to);
            if (fromType === 'R' && toType === 'I') retailerSet.add(flow.from);
            if (fromType === 'I' && toType === 'C') collectionSet.add(flow.to);
        });

        const retailerIds = Array.from(retailerSet);
        const collectionIds = Array.from(collectionSet);
        this.retailerClusterColors = {};
        this.collectionClusterColors = {};
        retailerIds.forEach((id, idx) => {
            this.retailerClusterColors[id] = this.getDistinctPaletteColor(idx);
        });
        collectionIds.forEach((id, idx) => {
            this.collectionClusterColors[id] = this.getDistinctPaletteColor(idx + retailerIds.length);
        });
    }

    getDistinctPaletteColor(index) {
        const palette = [
            '#1f77b4','#ff7f0e','#2ca02c','#d62728','#9467bd','#8c564b','#e377c2','#7f7f7f','#bcbd22','#17becf',
            '#393b79','#637939','#8c6d31','#843c39','#7b4173','#3182bd','#31a354','#756bb1','#e6550d','#636363',
            '#6baed6','#74c476','#9e9ac8','#fd8d3c','#969696','#9edae5','#c7e9c0','#dadaeb','#fdae6b','#bdbdbd'
        ];
        return palette[index % palette.length];
    }

    // Assign colors directly from VRP routes by depot
    assignClusterColorsFromRoutes(routes) {
        const retailerIds = (routes.delivery || []).map(r => r.depot);
        const collectionIds = (routes.pickup || []).map(r => r.depot);
        const uniqRetailers = [...new Set(retailerIds)];
        const uniqCollections = [...new Set(collectionIds)];
        this.retailerClusterColors = {};
        this.collectionClusterColors = {};
        uniqRetailers.forEach((id, idx) => { this.retailerClusterColors[id] = this.getDistinctPaletteColor(idx); });
        uniqCollections.forEach((id, idx) => { this.collectionClusterColors[id] = this.getDistinctPaletteColor(idx + uniqRetailers.length); });
    }

    resetMapView() {
        if (!this.networkMap) return;

        this.clearMapConnections();
        this.currentSolutionIndex = null;

        // Reset map title
        const mapSection = document.querySelector('#networkMapSection h5');
        mapSection.innerHTML = `
            <i class="fas fa-map-marked-alt me-2"></i>
            Supply Chain Network Map
        `;
    }

    // === SENSITIVITY ANALYSIS METHODS ===

    showSensitivityAnalysis() {
        console.log('🔬 Opening sensitivity analysis');
        
        // Hide other content and show sensitivity analysis
        document.getElementById('initialState').style.display = 'none';
        document.getElementById('resultsContent').style.display = 'none';
        document.getElementById('errorState').style.display = 'none';
        document.getElementById('sensitivityContent').style.display = 'block';
        
        // Disable optimization controls during sensitivity analysis
        document.getElementById('algorithmSelect').disabled = true;
        document.getElementById('timeLimitSelect').disabled = true;
        document.getElementById('runOptimization').disabled = true;
        document.querySelectorAll('input[name="demandMode"]').forEach(radio => radio.disabled = true);
    }

    exitSensitivityAnalysis() {
        console.log('🔙 Exiting sensitivity analysis');
        
        // Hide sensitivity analysis content
        document.getElementById('sensitivityContent').style.display = 'none';
        
        // Show appropriate content based on current state
        if (this.currentResults) {
            // If we have results, show them
            document.getElementById('resultsContent').style.display = 'block';
        } else {
            // Otherwise show initial state
            document.getElementById('initialState').style.display = 'block';
        }
        
        // Re-enable all optimization controls
        document.getElementById('algorithmSelect').disabled = false;
        document.getElementById('timeLimitSelect').disabled = false;
        document.getElementById('runOptimization').disabled = false;
        document.querySelectorAll('input[name="demandMode"]').forEach(radio => radio.disabled = false);
        
        // Reset sensitivity analysis form
        document.getElementById('sensitivityParameter').selectedIndex = 0;
        document.getElementById('sensitivitySlider').value = 0;
        document.getElementById('sensitivityValue').textContent = '0%';
        document.getElementById('sensitivitySliderContainer').style.display = 'none';
        document.getElementById('parameterValues').style.display = 'none';
        document.getElementById('runSensitivityAnalysis').disabled = true;
        document.getElementById('sensitivityResults').style.display = 'none';
        
        // Clear any stored parameters
        this.currentParameters = null;
    }

    async handleParameterChange() {
        const parameter = document.getElementById('sensitivityParameter').value;
        
        if (!parameter) {
            document.getElementById('sensitivitySliderContainer').style.display = 'none';
            document.getElementById('parameterValues').style.display = 'none';
            document.getElementById('runSensitivityAnalysis').disabled = true;
            return;
        }

        console.log(`📊 Selected parameter: ${parameter}`);
        
        // Show slider and enable run button
        document.getElementById('sensitivitySliderContainer').style.display = 'block';
        document.getElementById('runSensitivityAnalysis').disabled = false;
        
        // Reset slider
        document.getElementById('sensitivitySlider').value = 0;
        document.getElementById('sensitivityValue').textContent = '0%';
        
        // Load current parameter values
        await this.loadParameterValues(parameter);
    }

    async loadParameterValues(parameter) {
        try {
            const response = await fetch('/parameter-values', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    filepath: this.currentFilePath,
                    demand_mode: document.querySelector('input[name="demandMode"]:checked').value,
                    parameter: parameter
                })
            });

            const result = await response.json();
            
            if (result.success) {
                this.currentParameters = result;
                this.updateParameterDisplay();
            } else {
                throw new Error(result.error);
            }
        } catch (error) {
            console.error('Error loading parameter values:', error);
            this.showError(`Failed to load parameter values: ${error.message}`);
        }
    }

    handleSliderChange() {
        const slider = document.getElementById('sensitivitySlider');
        const percentage = parseInt(slider.value);
        
        document.getElementById('sensitivityValue').textContent = `${percentage}%`;
        
        if (this.currentParameters) {
            this.updateParameterDisplay(percentage);
        }
    }

    updateParameterDisplay(percentage = 0) {
        if (!this.currentParameters) return;
        
        const multiplier = 1 + (percentage / 100);
        const originalValues = this.currentParameters.values;
        const finalValues = originalValues.map(val => val * multiplier);
        
        // Display original values
        const originalDiv = document.getElementById('originalValues');
        originalDiv.innerHTML = originalValues.map(val => 
            `<div><code>${val.toFixed(2)}</code></div>`
        ).join('');
        
        // Display final values
        const finalDiv = document.getElementById('finalValues');
        finalDiv.innerHTML = finalValues.map(val => 
            `<div><code>${val.toFixed(2)}</code></div>`
        ).join('');
        
        document.getElementById('parameterValues').style.display = 'block';
    }

    async runSensitivityAnalysis() {
        if (this.sensitivityRunning) return;
        
        const parameter = document.getElementById('sensitivityParameter').value;
        const percentage = parseInt(document.getElementById('sensitivitySlider').value);
        
        if (!parameter || percentage === 0) {
            alert('Please select a parameter and set a non-zero percentage change.');
            return;
        }

        this.sensitivityRunning = true;
        console.log(`🔬 Running sensitivity analysis for ${parameter} at ${percentage}%`);
        
        // Show progress bar and disable controls
        document.getElementById('sensitivityProgress').style.display = 'block';
        document.getElementById('runSensitivityAnalysis').disabled = true;
        document.getElementById('sensitivityParameter').disabled = true;
        document.getElementById('sensitivitySlider').disabled = true;
        
        // Start progress simulation
        this.startProgressSimulation();
        
        try {
            const response = await fetch('/sensitivity', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    filepath: this.currentFilePath,
                    demand_mode: document.querySelector('input[name="demandMode"]:checked').value,
                    method: parseInt(document.getElementById('algorithmSelect').value),
                    time_limit: parseInt(document.getElementById('timeLimitSelect').value),
                    parameter: parameter,
                    percentage_change: percentage
                })
            });

            const result = await response.json();
            
            if (result.success) {
                this.displaySensitivityResults(result);
            } else {
                throw new Error(result.error);
            }
        } catch (error) {
            console.error('Sensitivity analysis failed:', error);
            this.showError(`Sensitivity analysis failed: ${error.message}`);
        } finally {
            this.sensitivityRunning = false;
            this.stopProgressSimulation();
            
            // Re-enable sensitivity analysis controls
            document.getElementById('runSensitivityAnalysis').disabled = false;
            document.getElementById('sensitivityParameter').disabled = false;
            document.getElementById('sensitivitySlider').disabled = false;
            
            // Re-enable optimization controls that were disabled during sensitivity analysis
            document.getElementById('algorithmSelect').disabled = false;
            document.getElementById('timeLimitSelect').disabled = false;
            document.getElementById('runOptimization').disabled = false;
            document.querySelectorAll('input[name="demandMode"]').forEach(radio => radio.disabled = false);
            
            // Hide progress after a short delay
            setTimeout(() => {
                document.getElementById('sensitivityProgress').style.display = 'none';
            }, 2000);
        }
    }

    displaySensitivityResults(results) {
        console.log('📈 Displaying sensitivity results:', results);
        
        // Show results section
        document.getElementById('sensitivityResults').style.display = 'block';
        
        // Prepare data for charts (filter out null values)
        const validResults = results.results.filter(r => 
            r.best_cost !== null && r.best_emissions !== null && r.best_satisfaction !== null
        );
        
        if (validResults.length === 0) {
            console.error('❌ No valid results found for sensitivity analysis');
            document.getElementById('sensitivityResults').innerHTML = `
                <div class="alert alert-warning">
                    <i class="fas fa-exclamation-triangle me-2"></i>
                    No valid optimization results found. The parameter change may have made the problem infeasible.
                </div>
            `;
            return;
        }
        
        const percentages = validResults.map(r => r.percentage);
        const costs = validResults.map(r => r.best_cost);
        const emissions = validResults.map(r => r.best_emissions);
        const satisfactions = validResults.map(r => r.best_satisfaction);
        
        console.log(`📊 Plotting ${validResults.length} valid data points out of ${results.results.length} total`);
        
        // Display summary values
        this.displaySensitivitySummary({ ...results, results: validResults });
        
        // Use setTimeout to ensure proper rendering and avoid overlapping
        setTimeout(() => {
            // Create cost chart
            this.createSensitivityChart('costSensitivityChart', percentages, costs, 'Total Cost', '#dc3545');
        }, 100);
        
        setTimeout(() => {
            // Create emissions chart
            this.createSensitivityChart('emissionsSensitivityChart', percentages, emissions, 'Emissions', '#fd7e14');
        }, 200);
        
        setTimeout(() => {
            // Create satisfaction chart
            this.createSensitivityChart('satisfactionSensitivityChart', percentages, satisfactions, 'Satisfaction', '#28a745');
        }, 300);
    }

    displaySensitivitySummary(results) {
        const firstResult = results.results[0];  // 0% change
        const lastResult = results.results[results.results.length - 1];  // Final % change
        
        const summaryDiv = document.getElementById('sensitivitySummary');
        
        // Calculate percentage changes
        const costChange = ((lastResult.best_cost - firstResult.best_cost) / firstResult.best_cost * 100).toFixed(2);
        const emissionChange = ((lastResult.best_emissions - firstResult.best_emissions) / firstResult.best_emissions * 100).toFixed(2);
        const satisfactionChange = ((lastResult.best_satisfaction - firstResult.best_satisfaction) / firstResult.best_satisfaction * 100).toFixed(2);
        
        summaryDiv.innerHTML = `
            <div class="col-md-4">
                <div class="card border-danger">
                    <div class="card-body text-center">
                        <h5 class="card-title text-danger">
                            <i class="fas fa-dollar-sign"></i> Total Cost
                        </h5>
                        <div class="mb-2">
                            <small class="text-muted">Original:</small><br>
                            <strong>${this.formatNumber(firstResult.best_cost)}</strong>
                        </div>
                        <div class="mb-2">
                            <small class="text-muted">Final:</small><br>
                            <strong>${this.formatNumber(lastResult.best_cost)}</strong>
                        </div>
                        <div class="badge ${costChange > 0 ? 'bg-danger' : 'bg-success'}">
                            ${costChange > 0 ? '+' : ''}${costChange}%
                        </div>
                    </div>
                </div>
            </div>
            <div class="col-md-4">
                <div class="card border-warning">
                    <div class="card-body text-center">
                        <h5 class="card-title text-warning">
                            <i class="fas fa-smog"></i> Emissions
                        </h5>
                        <div class="mb-2">
                            <small class="text-muted">Original:</small><br>
                            <strong>${this.formatNumber(firstResult.best_emissions)}</strong>
                        </div>
                        <div class="mb-2">
                            <small class="text-muted">Final:</small><br>
                            <strong>${this.formatNumber(lastResult.best_emissions)}</strong>
                        </div>
                        <div class="badge ${emissionChange > 0 ? 'bg-danger' : 'bg-success'}">
                            ${emissionChange > 0 ? '+' : ''}${emissionChange}%
                        </div>
                    </div>
                </div>
            </div>
            <div class="col-md-4">
                <div class="card border-success">
                    <div class="card-body text-center">
                        <h5 class="card-title text-success">
                            <i class="fas fa-smile"></i> Satisfaction
                        </h5>
                        <div class="mb-2">
                            <small class="text-muted">Original:</small><br>
                            <strong>${this.formatNumber(firstResult.best_satisfaction)}</strong>
                        </div>
                        <div class="mb-2">
                            <small class="text-muted">Final:</small><br>
                            <strong>${this.formatNumber(lastResult.best_satisfaction)}</strong>
                        </div>
                        <div class="badge ${satisfactionChange > 0 ? 'bg-success' : 'bg-danger'}">
                            ${satisfactionChange > 0 ? '+' : ''}${satisfactionChange}%
                        </div>
                    </div>
                </div>
            </div>
        `;
    }

    createSensitivityChart(containerId, xData, yData, title, color) {
        console.log(`📊 Creating chart for ${containerId} with ${xData.length} data points`);
        
        // Clear any existing chart
        const container = document.getElementById(containerId);
        if (!container) {
            console.error(`Chart container ${containerId} not found!`);
            return;
        }
        
        // Purge any existing plot
        Plotly.purge(containerId);
        
        const trace = {
            x: xData,
            y: yData,
            type: 'scatter',
            mode: 'lines+markers',
            line: { 
                color: color, 
                width: 4,
                shape: 'spline',
                smoothing: 0.3
            },
            marker: { 
                color: color, 
                size: 10,
                line: { color: 'white', width: 2 }
            },
            name: title,
            hovertemplate: '<b>%{y:.2f}</b> at %{x:.1f}% change<extra></extra>'
        };

        const layout = {
            xaxis: { 
                title: {
                    text: 'Parameter Change (%)',
                    font: { size: 14, color: '#333' }
                },
                showgrid: true,
                zeroline: true,
                zerolinecolor: '#666',
                gridcolor: '#eee'
            },
            yaxis: { 
                title: {
                    text: title,
                    font: { size: 14, color: '#333' }
                },
                showgrid: true,
                gridcolor: '#eee'
            },
            margin: { l: 80, r: 30, t: 30, b: 60 },
            showlegend: false,
            font: { size: 12, family: 'Arial, sans-serif' },
            plot_bgcolor: 'rgba(0,0,0,0)',
            paper_bgcolor: 'rgba(0,0,0,0)',
            hovermode: 'closest'
        };

        const config = {
            responsive: true,
            displayModeBar: false,
            staticPlot: false
        };

        try {
            Plotly.newPlot(containerId, [trace], layout, config);
            console.log(`✅ Successfully created chart for ${containerId}`);
        } catch (error) {
            console.error(`❌ Error creating chart for ${containerId}:`, error);
        }
    }

    startProgressSimulation() {
        let progress = 0;
        const progressBar = document.getElementById('sensitivityProgressBar');
        const progressText = document.getElementById('progressText');
        
        // Estimate total time (assuming 10-15 seconds per iteration)
        const estimatedTimePerIteration = 12000; // 12 seconds
        const totalIterations = 11; // 0% to target% in 11 steps
        const totalTime = estimatedTimePerIteration * totalIterations;
        const updateInterval = 500; // Update every 500ms
        
        const progressInterval = setInterval(() => {
            progress += (updateInterval / totalTime) * 100;
            
            if (progress >= 100) {
                progress = 100;
                clearInterval(progressInterval);
            }
            
            const currentIteration = Math.floor((progress / 100) * totalIterations);
            progressBar.style.width = `${progress}%`;
            progressText.textContent = `${currentIteration}/11`;
            
        }, updateInterval);
        
        // Store interval reference for cleanup
        this.progressInterval = progressInterval;
    }

    stopProgressSimulation() {
        if (this.progressInterval) {
            clearInterval(this.progressInterval);
            this.progressInterval = null;
        }
        
        // Set to 100% complete
        document.getElementById('sensitivityProgressBar').style.width = '100%';
        document.getElementById('progressText').textContent = '11/11';
    }

    handleDragOver(e) {
        e.preventDefault();
        e.stopPropagation();
        document.getElementById('fileUploadArea').classList.add('dragover');
    }

    handleDragLeave(e) {
        e.preventDefault();
        e.stopPropagation();
        document.getElementById('fileUploadArea').classList.remove('dragover');
    }

    handleFileDrop(e) {
        e.preventDefault();
        e.stopPropagation();
        document.getElementById('fileUploadArea').classList.remove('dragover');
        
        const files = e.dataTransfer.files;
        if (files.length > 0) {
            document.getElementById('fileInput').files = files;
            this.handleFileSelect({ target: { files: files } });
        }
    }

    async handleFileSelect(e) {
        const file = e.target.files[0];
        if (!file) return;

        // Validate file type
        if (!file.name.endsWith('.xlsx')) {
            this.showError('Please select an Excel (.xlsx) file.');
            return;
        }

        // Show loading
        this.showFileLoading();

        try {
            const formData = new FormData();
            formData.append('file', file);

            const response = await fetch('/upload', {
                method: 'POST',
                body: formData
            });

            const result = await response.json();

            if (result.success) {
                this.currentFilePath = result.filepath;
                this.locationData = result.locations;
                // Build quick lookup for node types
                this.buildNodeTypeMap();
                this.showFileSuccess(file.name);
                // Don't initialize map immediately - wait until needed
                console.log(`📍 Loaded ${result.locations.length} locations from Excel file`);
                document.getElementById('runOptimization').disabled = false;
                document.getElementById('sensitivityAnalysis').disabled = false;
            } else {
                throw new Error(result.error);
            }
        } catch (error) {
            this.showError(`File upload failed: ${error.message}`);
            document.getElementById('runOptimization').disabled = true;
        }
    }

    showFileLoading() {
        const fileInfo = document.getElementById('fileInfo');
        fileInfo.style.display = 'block';
        fileInfo.innerHTML = `
            <div class="alert alert-info">
                <div class="d-flex align-items-center">
                    <div class="spinner-border spinner-border-sm me-2" role="status"></div>
                    <span>Validating file...</span>
                </div>
            </div>
        `;
    }

    showFileSuccess(fileName) {
        const fileInfo = document.getElementById('fileInfo');
        
        fileInfo.style.display = 'block';
        fileInfo.innerHTML = `
            <div class="alert alert-success">
                <i class="fas fa-check-circle me-2"></i>
                <div>
                    <strong>File uploaded successfully!</strong><br>
                    <span class="text-muted">${fileName} is ready for optimization.</span><br>
                    <small class="text-info">
                        <i class="fas fa-info-circle me-1"></i>
                        File will remain available for multiple runs with different parameters.
                    </small>
                </div>
            </div>
        `;
    }

    async runOptimization() {
        if (!this.currentFilePath) {
            this.showError('Please upload a file first.');
            return;
        }

        // Get selected parameters
        const demandMode = document.querySelector('input[name="demandMode"]:checked').value;
        const method = document.getElementById('algorithmSelect').value;
        const timeLimit = parseInt(document.getElementById('timeLimitSelect').value);

        // Show loading state
        this.showLoadingState();
        
        // Start countdown timer for heuristic methods
        if (method === '1' || method === '2' || method === '4') {
            this.startCountdownTimer(timeLimit);
        }

        try {
            const response = await fetch('/optimize', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({
                    filepath: this.currentFilePath,
                    demand_mode: demandMode,
                    method: parseInt(method),
                    time_limit: timeLimit
                })
            });

            const result = await response.json();

            if (result.success) {
                this.stopCountdownTimer();
                this.currentResults = result;
                this.showResults(result);
            } else {
                this.stopCountdownTimer();
                throw new Error(result.error);
            }
        } catch (error) {
            this.stopCountdownTimer();
            this.showError(`Optimization failed: ${error.message}`);
        }
    }

    showLoadingState() {
        document.getElementById('initialState').style.display = 'none';
        document.getElementById('errorState').style.display = 'none';
        document.getElementById('resultsContent').style.display = 'none';
        document.getElementById('loadingState').style.display = 'block';
    }

    showResults(results) {
        // Hide loading and error states
        document.getElementById('loadingState').style.display = 'none';
        document.getElementById('errorState').style.display = 'none';
        document.getElementById('initialState').style.display = 'none';

        // Show results content
        document.getElementById('resultsContent').style.display = 'block';
        
        // Show network map section if we have location data
        if (this.locationData && this.locationData.length > 0) {
            // Initialize map when results are first shown (lazy loading)
            if (!this.networkMap) {
                this.initializeNetworkMap();
            } else {
                document.getElementById('networkMapSection').style.display = 'block';
                // Reset map to show all locations without connections
                this.resetMapView();
            }
        }

        // Update summary cards
        this.updateSummaryCards(results.summary);

        // Create 3D plot
        this.create3DPlot(results.plot);

        // Update solutions table
        this.updateSolutionsTable(results.solutions);

        // Add animation
        document.getElementById('resultsContent').classList.add('fade-in');
    }

    updateSummaryCards(summary) {
        document.getElementById('bestCost').textContent = this.formatNumber(summary.best_cost);
        document.getElementById('bestEmissions').textContent = this.formatNumber(summary.best_emissions);
        document.getElementById('bestSatisfaction').textContent = this.formatNumber(summary.best_satisfaction);
    }

    create3DPlot(plotData) {
        if (!plotData) {
            document.getElementById('paretoPlot').innerHTML = '<p class="text-center text-muted">No plot data available</p>';
            return;
        }

        try {
            const plotJSON = JSON.parse(plotData);
            Plotly.newPlot('paretoPlot', plotJSON.data, plotJSON.layout, {
                responsive: true,
                displayModeBar: true,
                modeBarButtonsToRemove: ['pan2d', 'lasso2d', 'select2d'],
                displaylogo: false
            });
        } catch (error) {
            console.error('Error creating plot:', error);
            document.getElementById('paretoPlot').innerHTML = '<p class="text-center text-danger">Error loading plot</p>';
        }
    }

    updateSolutionsTable(solutions) {
        const tbody = document.querySelector('#solutionsTable tbody');
        tbody.innerHTML = '';

        // Update table header to show count
        const tableHeader = document.querySelector('h5:has(+ .table-responsive)');
        if (tableHeader) {
            tableHeader.innerHTML = `
                <i class="fas fa-table me-2"></i>
                Pareto-Optimal Solutions (${solutions.length} unique solutions found)
            `;
        }

        solutions.forEach((solution, index) => {
            // Debug: Log solution structure for the first solution
            if (index === 0) {
                console.log('📊 Sample solution structure:', {
                    id: solution.id,
                    hasFlows: !!solution.flows,
                    flowCount: solution.flows ? solution.flows.length : 0,
                    sampleFlow: solution.flows && solution.flows.length > 0 ? solution.flows[0] : null,
                    facilities: solution.facilities
                });
            }
            
            // Generate facility summary
            const facilityCount = (solution.facilities.warehouses.length + 
                                 solution.facilities.collection_centers.length + 
                                 solution.facilities.repair_centers.length);
            const facilitySummary = `${solution.facilities.warehouses.length}W + ${solution.facilities.collection_centers.length}C + ${solution.facilities.repair_centers.length}P`;

            const row = document.createElement('tr');
            row.innerHTML = `
                <td><strong>#${solution.id}</strong></td>
                <td>${this.formatNumber(solution.objectives.cost)}</td>
                <td>${this.formatNumber(solution.objectives.emissions)}</td>
                <td>${this.formatNumber(solution.objectives.satisfaction)}</td>
                <td>
                    <small class="text-muted">${facilitySummary}</small><br>
                    <small>(${facilityCount} total facilities)</small>
                </td>
                <td>
                    <div class="btn-group-vertical btn-group-sm">
                        <button class="btn btn-outline-primary btn-sm mb-1" onclick="optimizer.showSolutionDetails(${index})">
                            <i class="fas fa-eye me-1"></i> Details
                        </button>
                        <button class="btn btn-map btn-sm" onclick="optimizer.showSolutionOnMap(${index})">
                            <i class="fas fa-map-marked-alt me-1"></i> View Map
                        </button>
                    </div>
                </td>
            `;
            tbody.appendChild(row);
        });

        // Show message if very few unique solutions found
        if (solutions.length < 5) {
            const messageRow = document.createElement('tr');
            messageRow.innerHTML = `
                <td colspan="6" class="text-center text-muted">
                    <small><i class="fas fa-info-circle me-1"></i>
                    Few unique solutions found. Try different demand modes or algorithm parameters for more diversity.</small>
                </td>
            `;
            tbody.appendChild(messageRow);
        }
    }

    showSolutionDetails(solutionIndex) {
        const solution = this.currentResults.solutions[solutionIndex];
        const modalBody = document.getElementById('solutionDetails');
        
        modalBody.innerHTML = `
            <div class="row">
                <div class="col-md-6">
                    <div class="facility-card">
                        <h6><i class="fas fa-warehouse me-2"></i>Objective Values</h6>
                        <div class="row">
                            <div class="col-sm-6">
                                <div class="facility-item">
                                    <strong>Total Cost:</strong><br>
                                    <span class="h5 text-primary">${this.formatNumber(solution.objectives.cost)}</span>
                                </div>
                            </div>
                            <div class="col-sm-6">
                                <div class="facility-item">
                                    <strong>Emissions:</strong><br>
                                    <span class="h5 text-success">${this.formatNumber(solution.objectives.emissions)}</span>
                                </div>
                            </div>
                        </div>
                        <div class="facility-item mt-2">
                            <strong>Customer Satisfaction:</strong><br>
                            <span class="h5 text-warning">${this.formatNumber(solution.objectives.satisfaction)}</span>
                        </div>
                    </div>
                </div>
                
                <div class="col-md-6">
                    <div class="facility-card">
                        <h6><i class="fas fa-dollar-sign me-2"></i>Pricing Strategy</h6>
                        <div class="facility-item">
                            <strong>Buy-back Segment:</strong> ${solution.pricing_strategy.segment}<br>
                            <strong>Price:</strong> $${solution.pricing_strategy.price}
                        </div>
                    </div>
                </div>
            </div>

            <div class="row mt-3">
                <div class="col-md-4">
                    <div class="facility-card">
                        <h6><i class="fas fa-warehouse me-2"></i>Warehouses (${solution.facilities.warehouses.length})</h6>
                        ${solution.facilities.warehouses.map(w => `
                            <div class="facility-item">
                                <strong>${w.id}</strong><br>
                                <small>Lat: ${w.location[0].toFixed(4)}, Lon: ${w.location[1].toFixed(4)}</small>
                            </div>
                        `).join('')}
                    </div>
                </div>
                
                <div class="col-md-4">
                    <div class="facility-card">
                        <h6><i class="fas fa-recycle me-2"></i>Collection Centers (${solution.facilities.collection_centers.length})</h6>
                        ${solution.facilities.collection_centers.map(c => `
                            <div class="facility-item">
                                <strong>${c.id}</strong><br>
                                <small>Lat: ${c.location[0].toFixed(4)}, Lon: ${c.location[1].toFixed(4)}</small>
                            </div>
                        `).join('')}
                    </div>
                </div>
                
                <div class="col-md-4">
                    <div class="facility-card">
                        <h6><i class="fas fa-tools me-2"></i>Repair Centers (${solution.facilities.repair_centers.length})</h6>
                        ${solution.facilities.repair_centers.map(p => `
                            <div class="facility-item">
                                <strong>${p.id}</strong><br>
                                <small>Lat: ${p.location[0].toFixed(4)}, Lon: ${p.location[1].toFixed(4)}</small>
                            </div>
                        `).join('')}
                    </div>
                </div>
            </div>

            <div class="row mt-3">
                <div class="col-12">
                    <div class="facility-card">
                        <h6><i class="fas fa-arrow-right me-2"></i>Material Flows (Top 20)</h6>
                        <div class="table-responsive">
                            <table class="table table-sm flow-table">
                                <thead>
                                    <tr>
                                        <th>From</th>
                                        <th>To</th>
                                        <th>Product</th>
                                        <th>Quantity</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    ${solution.flows.slice(0, 20).map(flow => `
                                        <tr>
                                            <td>${flow.from}</td>
                                            <td>${flow.to}</td>
                                            <td>${flow.product}</td>
                                            <td>${this.formatNumber(flow.quantity)}</td>
                                        </tr>
                                    `).join('')}
                                </tbody>
                            </table>
                        </div>
                        ${solution.flows.length > 20 ? `<small class="text-muted">Showing top 20 of ${solution.flows.length} flows</small>` : ''}
                    </div>
                </div>
            </div>
        `;

        // Show modal
        const modal = new bootstrap.Modal(document.getElementById('solutionModal'));
        modal.show();
    }

    showError(message) {
        document.getElementById('loadingState').style.display = 'none';
        document.getElementById('initialState').style.display = 'none';
        document.getElementById('resultsContent').style.display = 'none';
        
        const errorState = document.getElementById('errorState');
        const errorMessage = document.getElementById('errorMessage');
        
        errorMessage.textContent = message;
        errorState.style.display = 'block';
    }

    formatNumber(num) {
        if (num === null || num === undefined) return '-';
        if (typeof num === 'number') {
            return num.toLocaleString(undefined, { 
                minimumFractionDigits: 2, 
                maximumFractionDigits: 2 
            });
        }
        return num.toString();
    }

    // Utility method for downloading results
    downloadResults() {
        if (!this.currentResults) return;

        const data = {
            method: this.currentResults.method,
            demand_mode: this.currentResults.demand_mode,
            summary: this.currentResults.summary,
            solutions: this.currentResults.solutions
        };

        const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `supply_chain_results_${new Date().toISOString().slice(0, 10)}.json`;
        a.click();
        URL.revokeObjectURL(url);
    }
}

// Initialize the application
const optimizer = new SupplyChainOptimizer();

// Add download functionality to window for potential future use
window.downloadResults = () => optimizer.downloadResults();