import { useState,createContext } from "react";
import * as CustomTypes from '../types'

export let modelContext=createContext<CustomTypes.modelContextType|null>(null)

export function ModelContextProvider({children}:CustomTypes.props){
    const [defaultModel,setDefaultModel]=useState<string>("")
    const [modelsList,setModelsList]=useState<string[]>([])
    const [selectedModel,setSelectedModel]=useState<string>("")
    return(
        <modelContext.Provider value={{defaultModel,setDefaultModel,modelsList,setModelsList,selectedModel,setSelectedModel}}>
            {children}
        </modelContext.Provider>
    )
}
