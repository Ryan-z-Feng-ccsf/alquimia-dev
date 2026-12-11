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

#ifndef MCP_ALQUIMIA_ENGINE_PROCESS_HELPERS_H_
#define MCP_ALQUIMIA_ENGINE_PROCESS_HELPERS_H_

#include <stdbool.h>
#include <stdio.h>

#include "alquimia/alquimia_interface.h"
#include "cjson/cJSON.h"

/**
 * @brief State of one engine process: the Alquimia engine and its lifecycle.
 *
 * The JSON request dispatcher reads and advances this state machine.
 */
typedef struct {
  /* Alquimia engine and the opaque engine state it owns */
  AlquimiaInterface interface;
  void* engine_state;
  AlquimiaEngineStatus status;

  /* Set by Setup */
  AlquimiaSizes sizes;
  AlquimiaEngineFunctionality functionality;

  /* Allocated from sizes after Setup */
  AlquimiaState state;
  AlquimiaProperties properties;
  AlquimiaAuxiliaryData aux_data;
  AlquimiaProblemMetaData meta_data;
  AlquimiaAuxiliaryOutputData aux_output;

  /* Initial condition */
  AlquimiaGeochemicalCondition condition;

  /* Lifecycle: interface set up, data allocated, condition processed, session failed */
  bool setup_complete;
  bool allocated;
  bool initialized;
  bool failed;
  /* ONNX inference has neither auxiliary pH nor iterative convergence */
  bool is_onnx;

  /* Setup porosity and temperature [degC]. ProcessCondition overwrites both in
   * state (PFLOTRAN resets 25 degC, CrunchFlow uses the input condition's
   * temperature), so they are restored before every GetAuxiliaryOutput, as
   * BatchChemDriver does for porosity. */
  double porosity;
  double temperature;
  
  /* Simulation time [s] and reaction steps completed since initialization */
  double time;
  int total_steps;
} SimulationEngineSession;

/**
 * @brief Creates an error reply: {"success": false, "error": {operation, code, message}}.
 * @param[in] operation Lifecycle phase or request that failed.
 * @param[in] error_code Numeric status from the failing subsystem, or -1.
 * @param[in] message Human-readable reason.
 * @return New JSON tree owned by the caller (usually freed by EngineProcessSend()),
 *         or NULL on allocation failure.
 */
cJSON* EngineProcessError(const char* operation, int error_code, const char* message);

/**
 * @brief Creates a success reply: {"success": true, "result": result}.
 * @param[in] result Payload; the returned tree takes ownership of it.
 * @return New JSON tree owned by the caller (usually freed by EngineProcessSend()).
 */
cJSON* EngineProcessSuccess(cJSON* result);

/**
 * @brief Writes a reply as one JSON line and flushes the stream.
 * @param[in,out] response Reply stream.
 * @param[in] reply JSON tree; always freed, whether or not sending succeeds.
 * @return True only if serializing, writing and flushing all succeed.
 */
bool EngineProcessSend(FILE* response, cJSON* reply);

/**
 * @brief Reads a non-empty string field with a case-sensitive key.
 * @param[in] object JSON object to read; may be NULL.
 * @param[in] key Field name.
 * @return String owned by object, or NULL if the field is missing, not a string or empty.
 */
const char* EngineProcessJsonToString(const cJSON* object, const char* key);

/**
 * @brief Dispatches one request ("setup", "initialize", "react").
 * @param[in,out] simulation_session Session the request acts on.
 * @param[in] request Parsed JSON object holding "operation" and its arguments.
 * @return Reply owned by the caller.
 *
 * Enforces the order setup -> initialize -> react. A successful initialize or react
 * returns a state snapshot.
 */
cJSON* ExecuteEngineProcessRequest(SimulationEngineSession* simulation_session,
                                   const cJSON* request);

/**
 * @brief Shuts down the engine and frees the session's Alquimia data.
 * @param[in,out] simulation_session Session to tear down.
 * @return The engine's shutdown error code, or 0.
 *
 * Shutdown runs only after a completed setup; a failed native Setup may leave an
 * unusable engine pointer, which process exit reclaims instead.
 */
int EngineProcessCleanup(SimulationEngineSession* simulation_session);

#endif /* MCP_ALQUIMIA_ENGINE_PROCESS_HELPERS_H_ */
