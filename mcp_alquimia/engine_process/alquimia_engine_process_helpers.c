/* -*-  mode: c; c-default-style: "google"; indent-tabs-mode: nil -*- */

/*
** Alquimia Copyright (c) 2013-2016, The Regents of the University of California,
** through Lawrence Berkeley National Laboratory (subject to receipt of any
** required approvals from the U.S. Dept. of Energy).  All rights reserved.
**
** Alquimia is available under a BSD license. See LICENSE.txt for more
** information.
**
** If you have questions about your rights to use or distribute this software,
** please contact Berkeley Lab's Technology Transfer and Intellectual Property
** Management at TTD@lbl.gov referring to Alquimia (LBNL Ref. 2013-119).
**
** NOTICE.  This software was developed under funding from the U.S. Department
** of Energy.  As such, the U.S. Government has been granted for itself and
** others acting on its behalf a paid-up, nonexclusive, irrevocable, worldwide
** license in the Software to reproduce, prepare derivative works, and perform
** publicly and display publicly.  Beginning five (5) years after the date
** permission to assert copyright is obtained from the U.S. Department of Energy,
** and subject to any subsequent five (5) year renewals, the U.S. Government is
** granted for itself and others acting on its behalf a paid-up, nonexclusive,
** irrevocable, worldwide license in the Software to reproduce, prepare derivative
** works, distribute copies to the public, perform publicly and display publicly,
** and to permit others to do so.
*/

/* JSON protocol helpers and simulation session operations. */

#include "alquimia_engine_process_helpers.h"

#include <limits.h>
#include <math.h>
#include <string.h>
#include <unistd.h>

#include "alquimia/alquimia_memory.h"
#include "alquimia/alquimia_constants.h"
#include "alquimia/alquimia_util.h"

// Upper bound on reaction steps per react request; mirrored by the Python
// TimeConfigRequest so an oversized loop is refused before it starts.
static const int kMaxReactSteps = 10000;

cJSON* EngineProcessError(const char* operation, int error_code, const char* message)
{
  cJSON* reply = cJSON_CreateObject();
  cJSON_AddBoolToObject(reply, "success", false);
  cJSON* error = cJSON_AddObjectToObject(reply, "error");
  cJSON_AddStringToObject(error, "operation", operation);
  cJSON_AddNumberToObject(error, "code", error_code);
  cJSON_AddStringToObject(error, "message", message);
  return reply;
}

cJSON* EngineProcessSuccess(cJSON* result)
{
  cJSON* reply = cJSON_CreateObject();
  cJSON_AddBoolToObject(reply, "success", true);
  cJSON_AddItemToObject(reply, "result", result);
  return reply;
}

bool EngineProcessSend(FILE* response, cJSON* reply)
{
  char* text = cJSON_PrintUnformatted(reply);
  bool success = text &&
                 fprintf(response, "%s\n", text) >= 0 &&
                 fflush(response) == 0;
  cJSON_free(text);
  cJSON_Delete(reply);
  return success;
}

const char* EngineProcessJsonToString(const cJSON* object, const char* key)
{
  const cJSON* item = cJSON_GetObjectItemCaseSensitive(object, key);
  return cJSON_IsString(item) && item->valuestring[0] ? item->valuestring : NULL;
}

/**
 * @brief Reads a finite number field with a case-sensitive key.
 * @param[in] object JSON object to read.
 * @param[in] key Field name.
 * @param[out] value Destination; unchanged unless the field is valid.
 * @return True if the field exists, is a number and is finite (not NaN or Infinity).
 */
static bool JsonToNumber(const cJSON* object, const char* key, double* value)
{
  const cJSON* item = cJSON_GetObjectItemCaseSensitive(object, key);
  if (!cJSON_IsNumber(item) || !isfinite(item->valuedouble))
    return false;
  *value = item->valuedouble;
  return true;
}

/**
 * @brief Reads a whole number in [1, maximum] with a case-sensitive key.
 * @param[in] object JSON object to read.
 * @param[in] key Field name.
 * @param[in] maximum Largest accepted value.
 * @param[out] value Destination; unchanged unless the field is valid.
 * @return True if the field holds a whole number in [1, maximum].
 *
 * cJSON stores every number as a double, so fractional, non-finite and out-of-range
 * values are rejected before the cast.
 */
static bool JsonToPositiveInt(const cJSON* object, const char* key, int maximum, int* value)
{
  const cJSON* item = cJSON_GetObjectItemCaseSensitive(object, key);
  if (!cJSON_IsNumber(item) || !isfinite(item->valuedouble) ||
      item->valuedouble != floor(item->valuedouble) ||
      item->valuedouble < 1 || item->valuedouble > maximum)
    return false;
  *value = (int)item->valuedouble;
  return true;
}

/**
 * @brief Marks the session failed and returns the engine's status as an error reply.
 * @param[in,out] simulation_session Session whose status holds the engine failure.
 * @param[in] operation Lifecycle phase or request that failed.
 * @return New error reply owned by the caller, or NULL on allocation failure.
 *
 * Once failed, the session refuses every further request, so nothing runs on
 * corrupted engine state.
 */
static cJSON* FailEngineProcessSession(SimulationEngineSession* simulation_session,
                                       const char* operation)
{
  simulation_session->failed = true;
  return EngineProcessError(operation, simulation_session->status.error,
                            simulation_session->status.message);
}

/**
 * @brief Restores the setup porosity and temperature and recomputes auxiliary output.
 * @param[in,out] simulation_session Session whose state and auxiliary output are updated.
 * @return True on success; false if the engine reported an error in its status.
 *
 * Runs after every reaction step, as BatchChemDriver does, so a looped react request
 * reproduces the same sequence of single-step requests.
 */
static bool RefreshAuxiliaryOutput(SimulationEngineSession* simulation_session)
{
  simulation_session->state.porosity = simulation_session->porosity;
  simulation_session->state.temperature = simulation_session->temperature;
  simulation_session->interface.GetAuxiliaryOutput(
    &simulation_session->engine_state,
    &simulation_session->properties,
    &simulation_session->state,
    &simulation_session->aux_data,
    &simulation_session->aux_output,
    &simulation_session->status
  );
  return !simulation_session->status.error;
}

/**
 * @brief Adds an Alquimia double vector to a JSON object as an array.
 * @param[in,out] result JSON object that receives the array.
 * @param[in] key Field name of the array.
 * @param[in] vector Vector to add; an empty one gives [].
 * @return True on success; false, leaving result unchanged, if any element is NaN or
 *         Infinity, which JSON cannot represent.
 */
static bool AddAlquimiaVectorDoubleToJson(cJSON* result, const char* key,
                                          const AlquimiaVectorDouble* vector)
{
  for (int i = 0; i < vector->size; ++i) {
    if (!isfinite(vector->data[i]))
      return false;
  }
  cJSON_AddItemToObject(
    result, key,
    vector->size ? cJSON_CreateDoubleArray(vector->data, vector->size)
                 : cJSON_CreateArray()
  );
  return true;
}

/**
 * @brief Creates a state snapshot reply from the session's Alquimia state.
 * @param[in,out] simulation_session Session to read; marked failed on non-finite output.
 * @param[in] operation Request that triggered the snapshot, for error replies.
 * @return Success reply holding the snapshot, or an error reply.
 *
 * Holds time, total_steps, pH, temperature, porosity and the total_mobile,
 * total_immobile and mineral_volume_fraction vectors. Except for ONNX, which fills no
 * auxiliary output, it also passes on the engine's auxiliary output as reported:
 * mineral saturation indices and reaction rates, gas partial pressures, aqueous kinetic
 * rates, and primary free-ion concentrations and activity coefficients. Fields an
 * engine never fills stay zero from allocation; the MCP server, not this process,
 * knows which those are. Secondary species are not sent because Alquimia does not
 * name them.
 */
static cJSON* CreateEngineProcessSnapshot(SimulationEngineSession* simulation_session,
                                          const char* operation)
{
  AlquimiaState* state = &simulation_session->state;
  AlquimiaAuxiliaryOutputData* output = &simulation_session->aux_output;
  cJSON* result = cJSON_CreateObject();
  if ((!simulation_session->is_onnx && !isfinite(output->pH)) ||
      !isfinite(state->temperature) ||
      !AddAlquimiaVectorDoubleToJson(result, "total_mobile", &state->total_mobile) ||
      !AddAlquimiaVectorDoubleToJson(result, "total_immobile", &state->total_immobile) ||
      !AddAlquimiaVectorDoubleToJson(result, "mineral_volume_fraction",
                                     &state->mineral_volume_fraction) ||
      (!simulation_session->is_onnx &&
       (!AddAlquimiaVectorDoubleToJson(result, "aqueous_kinetic_rate",
                                       &output->aqueous_kinetic_rate) ||
        !AddAlquimiaVectorDoubleToJson(result, "mineral_saturation_index",
                                       &output->mineral_saturation_index) ||
        !AddAlquimiaVectorDoubleToJson(result, "mineral_reaction_rate",
                                       &output->mineral_reaction_rate) ||
        !AddAlquimiaVectorDoubleToJson(result, "gas_partial_pressure",
                                       &output->gas_partial_pressure) ||
        !AddAlquimiaVectorDoubleToJson(result, "primary_free_ion_concentration",
                                       &output->primary_free_ion_concentration) ||
        !AddAlquimiaVectorDoubleToJson(result, "primary_activity_coeff",
                                       &output->primary_activity_coeff)))) {
    cJSON_Delete(result);
    simulation_session->failed = true;
    return EngineProcessError(operation, -1, "Engine returned non-finite output");
  }
  cJSON_AddNumberToObject(result, "time", simulation_session->time);
  cJSON_AddNumberToObject(result, "total_steps", simulation_session->total_steps);
  if (!simulation_session->is_onnx)
    cJSON_AddNumberToObject(result, "pH", output->pH);
  else
    cJSON_AddNullToObject(result, "pH");
  cJSON_AddNumberToObject(result, "temperature", state->temperature);
  cJSON_AddNumberToObject(result, "porosity", state->porosity);
  return EngineProcessSuccess(result);
}

/**
 * @brief Adds an Alquimia string vector to a JSON object as an array.
 * @param[in,out] result JSON object that receives the array.
 * @param[in] key Field name of the array.
 * @param[in] vector Vector to add; an empty one gives [].
 */
static void AddAlquimiaVectorStringToJson(cJSON* result, const char* key,
                                          const AlquimiaVectorString* vector)
{
  cJSON_AddItemToObject(
    result, key,
    vector->size ? cJSON_CreateStringArray((const char* const*)vector->data, vector->size)
                 : cJSON_CreateArray()
  );
}

/**
 * @brief Validates the setup request, sets up the engine and allocates the session data.
 * @param[in,out] simulation_session Session to set up.
 * @param[in] request JSON object with engine, input_file, condition_name, water_density,
 *                    temperature, aqueous_pressure, porosity, volume and saturation.
 * @return Success reply holding the problem metadata, or an error reply.
 *
 * The metadata holds the primary, mineral, gas and aqueous kinetic names, which give
 * the order of the snapshot vectors, and the engine's temperature_dependent,
 * pressure_dependent and porosity_update functionality flags.
 */
static cJSON* SetupEngineProcessSession(SimulationEngineSession* simulation_session,
                                        const cJSON* request)
{
  const char* engine_name = EngineProcessJsonToString(request, "engine");
  const char* input_file = EngineProcessJsonToString(request, "input_file");
  const char* condition_name = EngineProcessJsonToString(request, "condition_name");
  AlquimiaState* state = &simulation_session->state;
  AlquimiaProperties* properties = &simulation_session->properties;
  if (simulation_session->setup_complete)
    return EngineProcessError("setup", -1, "Already set up");

  if (!engine_name || !input_file || !condition_name || strlen(condition_name) > 255 ||
      !JsonToNumber(request, "water_density", &state->water_density) ||
      !JsonToNumber(request, "temperature", &state->temperature) ||
      !JsonToNumber(request, "aqueous_pressure", &state->aqueous_pressure) ||
      !JsonToNumber(request, "porosity", &simulation_session->porosity) ||
      !JsonToNumber(request, "volume", &properties->volume) ||
      !JsonToNumber(request, "saturation", &properties->saturation)) {
    return EngineProcessError("setup", -1, "Missing or invalid setup parameters");
  }
  if (state->water_density <= 0 || state->temperature <= -273.15 ||
      state->aqueous_pressure <= 0 || simulation_session->porosity <= 0 ||
      simulation_session->porosity > 1 || properties->volume <= 0 ||
      properties->saturation <= 0 || properties->saturation > 1) {
    return EngineProcessError("setup", -1, "Physical parameters outside supported range");
  }
  simulation_session->temperature = state->temperature;

  if (access(input_file, R_OK) != 0)
    return EngineProcessError("setup", -1, "Input file is not readable");

  CreateAlquimiaInterface(engine_name, &simulation_session->interface,
                          &simulation_session->status);
  if (simulation_session->status.error)
    return FailEngineProcessSession(simulation_session, "setup");
  simulation_session->is_onnx = AlquimiaCaseInsensitiveStringCompare(
      engine_name, kAlquimiaStringOnnx);
  simulation_session->interface.Setup(
    input_file,
    true,
    &simulation_session->engine_state,
    &simulation_session->sizes,
    &simulation_session->functionality,
    &simulation_session->status
  );
  if (simulation_session->status.error)
    return FailEngineProcessSession(simulation_session, "setup");
  simulation_session->setup_complete = true;
  if (simulation_session->sizes.num_primary <= 0) {
    simulation_session->failed = true;
    return EngineProcessError("setup", -1,
                              "This engine process requires aqueous primary species");
  }

  AlquimiaSizes* sizes = &simulation_session->sizes;
  AllocateAlquimiaState(sizes, &simulation_session->state);
  AllocateAlquimiaProperties(sizes, &simulation_session->properties);
  AllocateAlquimiaAuxiliaryData(sizes, &simulation_session->aux_data);
  AllocateAlquimiaProblemMetaData(sizes, &simulation_session->meta_data);
  AllocateAlquimiaAuxiliaryOutputData(sizes, &simulation_session->aux_output);
  simulation_session->allocated = true;

  AllocateAlquimiaGeochemicalCondition((int)strlen(condition_name), 0, 0,
                                       &simulation_session->condition);
  strcpy(simulation_session->condition.name, condition_name);

  state->porosity = simulation_session->porosity;

  simulation_session->interface.GetProblemMetaData(&simulation_session->engine_state,
                                                   &simulation_session->meta_data,
                                                   &simulation_session->status);
  if (simulation_session->status.error)
    return FailEngineProcessSession(simulation_session, "setup");

  cJSON* result = cJSON_CreateObject();
  AlquimiaProblemMetaData* meta_data = &simulation_session->meta_data;
  AddAlquimiaVectorStringToJson(result, "primary_names", &meta_data->primary_names);
  AddAlquimiaVectorStringToJson(result, "mineral_names", &meta_data->mineral_names);
  AddAlquimiaVectorStringToJson(result, "gas_names", &meta_data->gas_names);
  AddAlquimiaVectorStringToJson(result, "aqueous_kinetic_names",
                                &meta_data->aqueous_kinetic_names);
  // Settings the engine declares it responds to; fixed after Setup
  AlquimiaEngineFunctionality* functionality = &simulation_session->functionality;
  cJSON* functionality_object = cJSON_AddObjectToObject(result, "functionality");
  cJSON_AddBoolToObject(functionality_object, "temperature_dependent",
                        functionality->temperature_dependent);
  cJSON_AddBoolToObject(functionality_object, "pressure_dependent",
                        functionality->pressure_dependent);
  cJSON_AddBoolToObject(functionality_object, "porosity_update",
                        functionality->porosity_update);
  // Only engine output is returned; snapshot vectors use AlquimiaState units
  // (alquimia_containers.h), which the MCP server describes to clients.
  return EngineProcessSuccess(result);
}

cJSON* ExecuteEngineProcessRequest(SimulationEngineSession* simulation_session,
                                   const cJSON* request)
{
  const char* operation = EngineProcessJsonToString(request, "operation");
  if (!operation)
    return EngineProcessError("request", -1, "Missing operation");
  if (simulation_session->failed)
    return EngineProcessError(operation, -1,
        "Simulation engine session failed; close and start a new engine process");

  if (strcmp(operation, "setup") == 0)
    return SetupEngineProcessSession(simulation_session, request);
  if (!simulation_session->setup_complete)
    return EngineProcessError(operation, -1, "Call setup first");

  if (strcmp(operation, "initialize") == 0) {
    if (simulation_session->initialized)
      return EngineProcessError(operation, -1, "Already initialized");

    simulation_session->interface.ProcessCondition(
      &simulation_session->engine_state,
      &simulation_session->condition,
      &simulation_session->properties,
      &simulation_session->state,
      &simulation_session->aux_data,
      &simulation_session->status
    );
    if (simulation_session->status.error)
      return FailEngineProcessSession(simulation_session, operation);
    simulation_session->initialized = true;
  } else if (strcmp(operation, "react") == 0) {
    double dt;
    int max_steps;
    if (!simulation_session->initialized)
      return EngineProcessError(operation, -1, "Call initialize first");

    // Reject every invalid value before the loop, leaving the session usable
    if (!JsonToNumber(request, "dt", &dt) || dt <= 0)
      return EngineProcessError(operation, -1, "dt must be a finite, positive number of seconds");
    if (!JsonToPositiveInt(request, "max_steps", kMaxReactSteps, &max_steps)) {
      char message[128];
      snprintf(message, sizeof(message), "max_steps must be an integer from 1 to %d",
               kMaxReactSteps);
      return EngineProcessError(operation, -1, message);
    }
    // A dt too small to change time would loop without advancing it
    if (simulation_session->time + dt == simulation_session->time ||
        !isfinite(simulation_session->time + dt * max_steps))
      return EngineProcessError(operation, -1,
                                "dt is too small or too large to advance the simulation time");
    if (max_steps > INT_MAX - simulation_session->total_steps)
      return EngineProcessError(operation, -1, "Session step count would overflow");

    for (int step = 1; step <= max_steps; ++step) {
      simulation_session->status.converged = false;
      simulation_session->interface.ReactionStepOperatorSplit(
        &simulation_session->engine_state,
        dt,
        &simulation_session->properties,
        &simulation_session->state,
        &simulation_session->aux_data,
        -999,
        &simulation_session->status
      );
      if (simulation_session->status.error)
        return FailEngineProcessSession(simulation_session, operation);
      // ONNX reports inference failures through status.error and has no solver
      // convergence flag. Chemistry solvers must still explicitly converge.
      if (!simulation_session->is_onnx && !simulation_session->status.converged) {
        char message[160];
        simulation_session->failed = true;
        snprintf(message, sizeof(message),
                 "Reaction step %d of %d did not converge; simulation_session cannot be continued",
                 step, max_steps);
        return EngineProcessError(operation, -1, message);
      }
      simulation_session->time += dt;
      ++simulation_session->total_steps;
      // The final step's refresh is shared with initialize below
      if (step < max_steps && !RefreshAuxiliaryOutput(simulation_session))
        return FailEngineProcessSession(simulation_session, operation);
    }
  } else {
    return EngineProcessError(operation, -1, "Unknown operation");
  }

  if (!RefreshAuxiliaryOutput(simulation_session))
    return FailEngineProcessSession(simulation_session, operation);
  return CreateEngineProcessSnapshot(simulation_session, operation);
}

int EngineProcessCleanup(SimulationEngineSession* simulation_session)
{
  int error = 0;
  if (simulation_session->setup_complete) {
    simulation_session->status.error = 0;
    simulation_session->interface.Shutdown(&simulation_session->engine_state,
                                           &simulation_session->status);
    error = simulation_session->status.error;
  }
  if (simulation_session->allocated) {
    FreeAlquimiaGeochemicalCondition(&simulation_session->condition);
    FreeAlquimiaState(&simulation_session->state);
    FreeAlquimiaProperties(&simulation_session->properties);
    FreeAlquimiaAuxiliaryData(&simulation_session->aux_data);
    FreeAlquimiaProblemMetaData(&simulation_session->meta_data);
    FreeAlquimiaAuxiliaryOutputData(&simulation_session->aux_output);
  }
  return error;
}
