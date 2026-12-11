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

/**
 * @file alquimia_engine_process.c
 * @brief Persistent Alquimia engine process for the MCP server.
 *
 * Authors: Zhuolei Feng, Sergi Molins
 *
 * Protocol: line-delimited JSON. Each request is one JSON object on one stdin line
 * of at most 16 KB, ending in a newline; a longer or unterminated line ends the
 * process with an error reply. Each reply is one unformatted JSON line written to
 * the file descriptor given by --response-fd and flushed at once. Engine
 * stdout/stderr go to the caller's log, never to the reply stream.
 */

#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "alquimia/alquimia_memory.h"
#include "alquimia_engine_process_helpers.h"
#if ALQUIMIA_NEED_PETSC
#include "petsc.h"
#endif

int main(int argc, char** argv)
{
  // Replies use their own descriptor so engine output on stdout cannot corrupt them
  if (argc != 3 || strcmp(argv[1], "--response-fd") != 0) {
    fprintf(stderr, "Usage: alquimia_engine_process --response-fd FD\n");
    return EXIT_FAILURE;
  }

  char* end;
  errno = 0;
  long fd = strtol(argv[2], &end, 10);
  if (errno || *end || fd < 3 || fd > 1024 * 1024)
    return EXIT_FAILURE;

  FILE* response = fdopen((int)fd, "w");
  if (!response)
    return EXIT_FAILURE;
  int exit_code = EXIT_SUCCESS;

#if ALQUIMIA_NEED_PETSC
  // PETSc must not parse this process's command line
  PetscErrorCode petsc_error = PetscInitializeNoArguments();
  if (petsc_error) {
    EngineProcessSend(response, EngineProcessError("startup", (int)petsc_error,
                                                   "PETSc initialization failed"));
    fclose(response);
    return EXIT_FAILURE;
  }
  PetscInitializeFortran();
#endif

  SimulationEngineSession simulation_session = {0};
  AllocateAlquimiaEngineStatus(&simulation_session.status);

  bool closing = false;

  // Parse the JSON request from Python Process （16KB)
  char line[16384];

  if (!EngineProcessSend(response, EngineProcessSuccess(cJSON_CreateString("ready"))))
    exit_code = EXIT_FAILURE;

  while (!exit_code && fgets(line, sizeof(line), stdin)) {
    if (!strchr(line, '\n')) {
      EngineProcessSend(response, EngineProcessError(
          "request", -1, "Request is too long or not newline terminated"));
      exit_code = EXIT_FAILURE;
      break;
    }
    
    // Parse JSON to cJSON object
    cJSON* request = cJSON_ParseWithOpts(line, NULL, true);
    const char* operation = EngineProcessJsonToString(request, "operation");
    if (operation && strcmp(operation, "close") == 0) {
      closing = true;
      cJSON_Delete(request);
      break;
    }

    cJSON* reply = cJSON_IsObject(request) ?
        ExecuteEngineProcessRequest(&simulation_session, request) :
        EngineProcessError("request", -1, "Expected a JSON object");
    cJSON_Delete(request);

    if (!EngineProcessSend(response, reply))
      exit_code = EXIT_FAILURE;
  }

  int shutdown_error = EngineProcessCleanup(&simulation_session);
  if (shutdown_error)
    exit_code = EXIT_FAILURE;
  FreeAlquimiaEngineStatus(&simulation_session.status);

#if ALQUIMIA_NEED_PETSC
  if (PetscFinalize())
    exit_code = EXIT_FAILURE;
#endif

  if (closing && !EngineProcessSend(response, exit_code ?
      EngineProcessError("close", -1, "Native shutdown/finalization failed; see engine log") :
      EngineProcessSuccess(cJSON_CreateString("closed"))))
    exit_code = EXIT_FAILURE;
  fclose(response);
  return exit_code;
}
